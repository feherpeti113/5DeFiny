"""PERIMETER-ROBUSTNESS-01: opt-in normalization of perimeter offset rings.

Fixtures are built backwards: an inset polygon N (the intended centreline, material on the left) is
chosen, and the material is N with every edge line moved out by d. The offset of that material
is N up to rounding, so N is the oracle and the length of any inset edge is a free parameter."""
import contextlib
import csv
import importlib.util
import io
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import trimesh

from core import slicer
from core.slicing import geometry_integration as gi
from core.slicing import geometry_knowledge as gk
from core.slicing import perimeter_normalization as pn
from core.slicing import perimeter_offset as po
from core.slicing.planar_contours import ContourTopologyError
from core.slicing.planar_infill import _rings, validate_rings

REPO = Path(__file__).resolve().parents[5]
D, TAU = 0.2, 1e-5
BELOW = (1e-3, 0.02, 0.36, 0.5, 0.84, 0.999)        # inset edge length / tau: MATH-10 rejects
ABOVE = (1.001, 1.5, 20.0)                           # MATH-10 accepts


# ------------------------------------------------------------------ fixtures
def material(inset, d=D):
    """The ring whose offset by d is ``inset`` (material left): edge lines moved right by d."""
    p = np.asarray(inset, float)
    e = np.roll(p, -1, axis=0) - p
    e /= np.linalg.norm(e, axis=1)[:, None]
    base = p + d * np.c_[e[:, 1], -e[:, 0]]
    out = []
    for i in range(len(p)):
        q, f, r, g = base[i - 1], e[i - 1], base[i], e[i]
        t = ((r[0] - q[0]) * g[1] - (r[1] - q[1]) * g[0]) / (f[0] * g[1] - f[1] * g[0])
        out.append(q + t * f)
    return np.array(out)


def turtle(start, heading, steps, first=0.0):
    """Vertices of a path: (length, left turn in degrees after it) steps."""
    points, angle = [np.asarray(start, float)], heading + first
    for length, turn in steps:
        a = math.radians(angle)
        points.append(points[-1] + length * np.array([math.cos(a), math.sin(a)]))
        angle += turn
    return points


def chamfer(r):
    """20 x 12 rectangle, one corner cut by an edge of length r (turns 45 + 45)."""
    c = r / math.sqrt(2)
    return [(0, 0), (20, 0), (20, 12 - c), (20 - c, 12), (0, 12)]


def acute(r):
    """A 10 degree tip cut by an edge of length r."""
    t = math.radians(5)
    x = r / (2 * math.tan(t))
    return [(-12, -12 * math.tan(t)), (-12, 12 * math.tan(t))][::-1] + [
        (-x, -r / 2), (-x, r / 2)]


def shallow(r):
    """A short edge with turns of 1.5 and 2 degrees on an almost straight side."""
    side = turtle((0, 0), 0.0, [(7.0, 1.5), (r, 2.0), (9.0, 86.5)])
    end = side[-1]
    return [*side, (end[0], end[1] + 10), (0, end[1] + 10)]


def jog(r):
    """A left turn of 60 and a right turn of 30 degrees at the ends of the short edge."""
    side = turtle((0, 0), 0.0, [(8.0, 60.0), (r, -30.0), (6.0, 60.0)])
    end = side[-1]
    return [*side, (end[0], end[1] + 6), (0, end[1] + 6)]


def triple(r):
    """Two consecutive short edges (three vertices within tau when r <= tau)."""
    side = turtle((0, 0), 0.0, [(10.0, 30.0), (r / 2, 30.0), (r / 2, 30.0)])
    end = side[-1]
    return [*side, (end[0], end[1] + 8), (0, end[1] + 8)]


INSETS = {'chamfer': chamfer, 'acute': acute, 'shallow': shallow, 'jog': jog, 'triple': triple}


def box(x0, y0, x1, y1, hole=False):
    ring = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return ring[::-1] if hole else ring


def notched_hole(r):
    """Clockwise hole (material left) with one corner pointing into the hole, cut by r."""
    c = r / math.sqrt(2)
    return [(40, 30), (40, 36), (44 - c, 36), (44, 36 + c), (44, 42), (52, 42), (52, 30)]


def closed(ring):
    ring = np.asarray(ring, float)
    return np.concatenate((ring, ring[:1]))


def area(ring):
    return po._shoelace(np.asarray(ring, float))


def offset(rings, d=D, tau=TAU, normalizer=None, stats=None):
    return po.offset_rings([closed(r) for r in rings], d, tau, normalizer=normalizer, stats=stats)


def codes(call):
    try:
        call()
    except ContourTopologyError as exc:
        return sorted({d['code'] for d in exc.diagnostics})
    return None


def hausdorff(first, second):
    """Vertex-to-polygon distance, both ways."""
    def one(a, b):
        b, c = np.asarray(b, float), np.roll(np.asarray(b, float), -1, axis=0)
        return max(float(pn._point_segment(p, b, c).min()) for p in np.asarray(a, float))
    return max(one(first, second), one(second, first))


def bitwise(first, second):
    return len(first) == len(second) and all(
        np.asarray(a).shape == np.asarray(b).shape
        and np.asarray(a).tobytes() == np.asarray(b).tobytes() for a, b in zip(first, second))


class ResidualEdgeTests(unittest.TestCase):
    """OFFSET_RESIDUAL_EDGE_V1 on single rings."""

    def check(self, inset, rings=None, *, tau=TAU):
        rings = [material(inset)] if rings is None else rings
        self.assertEqual(codes(lambda: offset(rings, tau=tau)), [pn.ELIGIBLE_CODE])
        normalizer = pn.PerimeterNormalizer()
        out = offset(rings, tau=tau, normalizer=normalizer)
        validate_rings(_rings(out), tau)
        event, = normalizer.events
        self.assertEqual((event['status'], event['rule']), (pn.ACCEPTED, pn.RESIDUAL_EDGE))
        self.assertEqual(event['certificate']['violations'], [])
        self.assertLessEqual(event['deviation_mm'], tau)
        self.assertGreaterEqual(event['area_loss_mm2'], 0.0)
        self.assertGreaterEqual(pn.boundary_clearance(_rings(out), _rings(rings), 2 * D),
                                D - 1e-12)
        return out, event, normalizer

    def test_every_family_below_the_tolerance(self):
        for name, family in INSETS.items():
            for ratio in BELOW:
                with self.subTest(name=name, ratio=ratio):
                    inset = np.array(family(ratio * TAU))
                    out, event, _ = self.check(inset)
                    self.assertEqual(len(out), 1)
                    self.assertLessEqual(hausdorff(out[0][:-1], inset), TAU + 1e-11)
                    removed = sum(m['members'] - 1 for m in event['merges'])
                    self.assertEqual(len(out[0]) - 1, len(inset) - removed)
                    self.assertEqual(removed, 2 if name == 'triple' else 1)

    def test_above_the_tolerance_is_math10_bit_for_bit(self):
        for name, family in INSETS.items():
            for ratio in ABOVE:
                with self.subTest(name=name, ratio=ratio):
                    factor = 2.5 if name == 'triple' else 1.0     # two edges of r / 2
                    rings = [material(family(factor * ratio * TAU))]
                    normalizer = pn.PerimeterNormalizer()
                    self.assertTrue(bitwise(offset(rings), offset(rings, normalizer=normalizer)))
                    self.assertEqual(normalizer.events, [])

    def test_edge_already_consumed_is_math10(self):
        """The source edge is too short to survive: no residual edge, nothing to normalize."""
        for missing in (1e-9, 1e-6, 1e-3):
            rings = [material(chamfer(1.0))]
            p = rings[0]
            c = (2 * D * math.tan(math.radians(22.5)) - missing) / math.sqrt(2)
            p[2], p[3] = (p[2, 0], p[4, 1] - c), (p[2, 0] - c, p[4, 1])
            normalizer = pn.PerimeterNormalizer()
            out = offset(rings, normalizer=normalizer)
            self.assertTrue(bitwise(out, offset(rings)))
            self.assertEqual((len(out[0]) - 1, normalizer.events), (4, []))

    def test_tolerance_scales(self):
        for tau in (1e-7, 1e-6, 3e-5, 1e-3):
            with self.subTest(tau=tau):
                self.check(chamfer(0.5 * tau), tau=tau)

    def test_offset_distances(self):
        for d in (0.05, 0.3, 0.6):
            rings = [material(chamfer(0.5 * TAU), d)]
            self.assertEqual(codes(lambda: offset(rings, d)), [pn.ELIGIBLE_CODE])
            out = offset(rings, d, normalizer=pn.PerimeterNormalizer())
            self.assertEqual(len(out[0]) - 1, 4)

    def test_moves_into_the_material_only(self):
        for name, family in INSETS.items():
            inset = np.array(family(0.8 * TAU))
            out, event, _ = self.check(inset)
            self.assertLessEqual(area(out[0][:-1]), area(inset) + 1e-12, name)
        # a jog keeps its right-turn end: removing it would move the ring towards the boundary
        out, event, _ = self.check(jog(0.5 * TAU))
        right = np.array(jog(0.5 * TAU))[2]
        self.assertLess(np.linalg.norm(out[0] - right, axis=1).min(), 1e-12)

    def test_several_short_edges_in_one_section(self):
        c = 0.5 * TAU / math.sqrt(2)
        inset = [(c, 0), (20 - c, 0), (20, c), (20, 12 - c), (20 - c, 12), (c, 12), (0, 12 - c),
                 (0, c)]
        out, event, normalizer = self.check(inset)
        self.assertEqual((len(out[0]) - 1, len(event['merges'])), (4, 4))
        self.assertEqual(normalizer.counts['vertices_removed'], 4)

    def test_hole_and_nested_island(self):
        rings = [box(0, 0, 80, 60), material(notched_hole(0.5 * TAU)), material(chamfer(0.3 * TAU))
                 + (41.0, 31.0)]
        rings[2] = rings[2] * (0.25, 0.25) + (34.0, 25.0)         # island (scaled) in the hole
        self.assertEqual(codes(lambda: offset(rings)), [pn.ELIGIBLE_CODE])
        normalizer = pn.PerimeterNormalizer()
        stats = {}
        out = offset(rings, normalizer=normalizer, stats=stats)
        self.assertEqual(sorted(area(r[:-1]) > 0 for r in out), [False, True, True])
        self.assertEqual(sorted(stats['source_island']), [0, 0, 2])
        self.assertEqual(normalizer.events[0]['status'], pn.ACCEPTED)
        self.assertEqual(normalizer.topology, [])
        hole, = (r for r in out if area(r[:-1]) < 0)
        self.assertLessEqual(hausdorff(hole[:-1], notched_hole(0.5 * TAU)), TAU + 1e-11)

    def test_collapse_run_rules(self):
        from fractions import Fraction as F

        def q(*p):
            return tuple(F(x) for x in p)
        a, p1, p2, b = q(0, 0), q(4, 0), q(5, 1), q(5, 5)         # left 45, left 45: a tie
        kept, removed, loss = pn.collapse_run(a, [p1, p2], b)
        self.assertEqual((kept, removed, loss), (p1, [p2], 2))    # largest goes
        kept, _, _ = pn.collapse_run(a, [q(4, 0), q(5, 1)], q(20, 17))  # left 45, left ~1.9
        self.assertEqual(kept, q(4, 0))
        self.assertIsNone(pn.collapse_run(q(0, 0), [q(4, 0), q(5, -1)], q(5, -5)))   # right, right
        kept, removed, loss = pn.collapse_run(q(0, 0), [q(1, 0), q(2, 0), q(3, 1)], q(3, 9))
        self.assertEqual(kept, q(2, 0))                           # straight first, then the tie
        self.assertEqual(len(removed), 2)


class InvarianceTests(unittest.TestCase):
    def section(self, r=0.5 * TAU):
        return [np.array(box(-5.0, -5.0, 80.0, 60.0)),
                material(notched_hole(r)), material(box(10, 10, 20, 20, hole=True))]

    def normalized(self, rings):
        normalizer = pn.PerimeterNormalizer()
        out = offset(rings, normalizer=normalizer)
        self.assertEqual([e['status'] for e in normalizer.events], [pn.ACCEPTED])
        return out

    def test_ring_order_start_and_direction(self):
        rings = self.section()
        want = self.normalized(rings)
        rng = np.random.default_rng(1)
        for _ in range(12):
            variant = [np.roll(r, int(rng.integers(len(r))), axis=0) for r in rings]
            variant = [r[::-1] if rng.integers(2) else r for r in variant]
            variant = [variant[i] for i in rng.permutation(len(variant))]
            self.assertTrue(bitwise(self.normalized(variant), want))

    def test_redundant_vertices(self):
        """Extra points on the edges: same verdict, rings and region (within tau)."""
        rng = np.random.default_rng(2)
        for name, family in INSETS.items():
            inset = np.array(family(0.5 * TAU))
            ring = material(inset)
            for parts in (2, 3, 5):
                extra = []
                for p, q in zip(ring, np.roll(ring, -1, axis=0)):
                    if np.linalg.norm(q - p) > 1.0:      # the edges next to the short one
                        ts = np.sort(rng.uniform(0.2, 0.8, parts - 1))
                    else:
                        ts = np.arange(1, parts) / parts
                    extra += [p] + [p + t * (q - p) for t in ts]
                with self.subTest(name=name, parts=parts):
                    normalizer = pn.PerimeterNormalizer()
                    out = offset([np.array(extra)], normalizer=normalizer)
                    self.assertEqual(len(out), 1)
                    self.assertLessEqual(hausdorff(out[0][:-1], inset), TAU + 1e-9)
                    self.assertTrue(all(e['status'] == pn.ACCEPTED for e in normalizer.events))

    def test_rigid_motions_and_mirror(self):
        for name, family in INSETS.items():
            inset = np.array(family(0.4 * TAU))
            for angle, shift, mirror in ((0.0, (0, 0), False), (17.0, (3, -8), False),
                                         (90.0, (-250, 480), False), (123.4, (90, 90), True),
                                         (211.0, (481, 115), True)):
                t = math.radians(angle)
                rotation = np.array([[math.cos(t), math.sin(t)], [-math.sin(t), math.cos(t)]])
                moved = inset * ((-1, 1) if mirror else (1, 1))
                moved = (moved[::-1] if mirror else moved) @ rotation + shift
                with self.subTest(name=name, angle=angle, mirror=mirror):
                    out = self.normalized([material(moved)])
                    self.assertLessEqual(hausdorff(out[0][:-1], moved), TAU + 1e-10)

    def test_deterministic(self):
        first, second = (self.normalized(self.section()) for _ in range(2))
        self.assertTrue(bitwise(first, second))


class TopologyChangeTests(unittest.TestCase):
    """Legitimate changes are reported, not repaired; they do not hide or cause a rejection."""

    DUMBBELL = [(0, 0), (10, 0), (10, 4.85), (12, 4.85), (12, 0), (22, 0), (22, 10), (12, 10),
                (12, 5.15), (10, 5.15), (10, 10), (0, 10)]

    def run_case(self, rings):
        normalizer = pn.PerimeterNormalizer().at(3, 0.7)
        out = offset(rings, normalizer=normalizer)
        changes = [c for entry in normalizer.topology for c in entry['changes']]
        self.assertTrue(all((e['layer'], e['slice_z_mm']) == (3, 0.7)
                            for e in normalizer.topology))
        return out, {c['change']: c for c in changes}, normalizer

    def test_vanished_island(self):
        out, changes, normalizer = self.run_case([box(0, 0, 20, 10), box(30, 0, 50, 0.3)])
        self.assertEqual((len(out), list(changes)), (1, ['VANISHED_ISLAND']))
        self.assertEqual((changes['VANISHED_ISLAND']['island'], normalizer.events), (1, []))
        self.assertAlmostEqual(changes['VANISHED_ISLAND']['area_mm2'], 6.0)
        self.assertLess(changes['VANISHED_ISLAND']['mean_half_width_mm'], D)

    def test_dropped_ring_is_reported(self):
        width = 2 * D + 0.5 * TAU                 # an inset of width tau / 2: below the resolution
        out, changes, _ = self.run_case([box(0, 0, 20, 10), box(30, 0, 50, width)])
        self.assertEqual(len(out), 1)
        self.assertEqual(sorted(changes), ['DROPPED_RING', 'VANISHED_ISLAND'])

    def test_narrow_walls_above_the_resolution_are_kept(self):
        """A wall whose inset is a few tau wide is printable: it keeps its centreline."""
        for factor in (3.0, 10.0, 1e3):
            out, changes, normalizer = self.run_case([box(0, 0, 20, 2 * D + factor * TAU)])
            self.assertEqual((len(out), changes, normalizer.events), (1, {}, []))
            self.assertAlmostEqual(np.ptp(out[0][:, 1]), factor * TAU, places=12)

    def test_split_island_with_short_edges(self):
        chamfered = material(chamfer(0.5 * TAU)) + (40.0, 0.0)
        out, changes, normalizer = self.run_case([self.DUMBBELL, chamfered])
        self.assertEqual((len(out), changes['SPLIT_ISLAND']['parts']), (3, 2))
        self.assertEqual([e['status'] for e in normalizer.events], [pn.ACCEPTED])

    def test_merged_and_opened_holes(self):
        outer = box(0, 0, 40, 20)
        close = [outer, box(4, 4, 8, 8, True), box(8.3, 4, 12, 8, True),
                 box(30, 0.3, 34, 6, True)]                 # 0.3 mm walls < 2 d
        out, changes, _ = self.run_case(close)
        self.assertEqual(sorted(changes), ['MERGED_HOLES', 'OPENED_HOLE'])
        self.assertEqual(changes['MERGED_HOLES']['holes'], [1, 2])
        self.assertEqual(changes['OPENED_HOLE']['hole'], 3)
        self.assertEqual(sorted(area(r[:-1]) > 0 for r in out), [False, True])

    def test_unchanged_topology_reports_nothing(self):
        rings = [box(0, 0, 20, 20), box(5, 5, 15, 15, True), box(8, 8, 12, 12)]
        out, changes, _ = self.run_case(rings)
        self.assertEqual((len(out), changes), (3, {}))


class RejectionTests(unittest.TestCase):
    """Everything that is not one short edge keeps the MATH-10 verdict."""

    def rejected(self, rings, reason, *, policy=None):
        base = codes(lambda: offset(rings))
        self.assertIsNotNone(base)
        normalizer = pn.PerimeterNormalizer(policy)
        with self.assertRaises(po.PerimeterOffsetError) as ctx:
            offset(rings, normalizer=normalizer)
        got = [d['code'] for d in ctx.exception.diagnostics]
        self.assertEqual(sorted(set(got[:-1])), base)                # MATH-10 codes kept first
        self.assertEqual(got[-1], 'PERIMETER_NORMALIZATION_' + reason)
        event, = normalizer.events
        self.assertEqual((event['status'], event['reason']), (pn.REJECTED, reason))
        return event

    def test_neck_within_tolerance_of_closing(self):
        gap = 2 * D + 0.5 * TAU
        neck = [(0, 0), (10, 0), (10, 5 - gap / 2), (12, 5 - gap / 2), (12, 0), (22, 0), (22, 10),
                (12, 10), (12, 5 + gap / 2), (10, 5 + gap / 2), (10, 10), (0, 10)]
        event = self.rejected([neck], 'NOT_ELIGIBLE')
        self.assertEqual(event['rule'], pn.AMBIGUOUS_CONTACT)

    def test_wall_within_tolerance_between_holes(self):
        outer = box(0, 0, 40, 20)
        gap = 2 * D + 0.5 * TAU
        rings = [outer, box(4, 4, 8, 8, True), box(8 + gap, 4, 12, 8, True)]
        self.rejected(rings, 'NOT_ELIGIBLE')

    def test_chain_wider_than_tolerance(self):
        r = 0.8 * TAU
        side = turtle((0, 0), 0.0, [(10.0, 30.0), (r, 30.0), (r, 30.0)])
        end = side[-1]
        ring = material([*side, (end[0], end[1] + 8), (0, end[1] + 8)])
        base = codes(lambda: offset([ring]))
        self.assertIn('INVALID_OFFSET_RING:AMBIGUOUS_VERTEX', base)
        self.rejected([ring], 'NOT_ELIGIBLE')

    def test_one_ambiguous_contact_rejects_the_whole_section(self):
        gap = 2 * D + 0.5 * TAU
        rings = [box(0, 0, 40, 20), box(4, 4, 8, 8, True), box(8 + gap, 4, 12, 8, True),
                 material(chamfer(0.5 * TAU)) + (60.0, 0.0)]
        self.rejected(rings, 'NOT_ELIGIBLE')

    def test_observe_only_policy(self):
        policy = pn.PerimeterNormalizationPolicy(residual_edges=False)
        self.rejected([material(chamfer(0.5 * TAU))], 'DISABLED', policy=policy)

    def test_near_contact_and_wide_cluster_guards(self):
        """Defensive branches: the rings of another section under a ZERO_LENGTH_EDGE error."""
        from fractions import Fraction
        error = po.PerimeterOffsetError([{'component': 0, 'code': pn.ELIGIBLE_CODE}])

        def exact(*rings):
            return [[(Fraction(float(x)), Fraction(float(y))) for x, y in r] for r in rings]
        source = [np.array(box(0, 0, 60, 60), float)]
        two = exact(box(5, 5, 10, 10), box(10 + 0.5 * TAU, 10 + 0.1 * TAU, 15, 15))
        chain = exact([(5, 5), (15, 5), (15 + .8 * TAU, 5 + .1 * TAU), (15 + 1.6 * TAU, 5 + .3 * TAU),
                       (15, 15)])
        for rings, reason in ((two, 'NEAR_CONTACT'), (chain, 'WIDE_CLUSTER')):
            normalizer = pn.PerimeterNormalizer()
            with self.assertRaises(po.PerimeterOffsetError) as ctx:
                normalizer.resolve(rings, error, source, D, TAU)
            self.assertEqual(ctx.exception.diagnostics[-1]['code'],
                             'PERIMETER_NORMALIZATION_' + reason)

    def test_invalid_input_is_not_reached(self):
        bowtie = [(0, 0), (2, 2), (2, 0), (0, 2)]
        normalizer = pn.PerimeterNormalizer()
        self.assertEqual(codes(lambda: offset([bowtie], normalizer=normalizer)),
                         codes(lambda: offset([bowtie])))
        self.assertEqual((normalizer.events, dict(normalizer.counts)), ([], {}))


class CertificateTests(unittest.TestCase):
    """Negative controls of OFFSET_REGION_CERTIFICATE_V1: each fault alone is found."""

    def setUp(self):
        self.source = [np.array(box(0, 0, 40, 30), float), np.array(box(10, 10, 20, 20, True), float)]
        self.inset = _rings(offset(self.source))

    def check(self, output, *, deviation=0.0, intended=None):
        return pn.certificate(self.inset if intended is None else intended, output, self.source,
                              D, TAU, deviation=deviation)

    def test_accepts_the_inset(self):
        result = self.check([r.copy() for r in self.inset])
        self.assertEqual((result['status'], result['violations']), (pn.ACCEPTED, []))
        self.assertAlmostEqual(result['clearance_mm'], D, places=12)

    def test_faults(self):
        outer, hole = sorted(self.inset, key=lambda r: -abs(area(r)))
        intended = [outer, hole]
        moved = outer.copy()
        moved[0] -= 1e-6                                              # 1 nm towards the boundary
        self.assertEqual(set(self.check([moved, hole], intended=intended)['violations']),
                         {'NEW_VERTEX', 'CLEARANCE'})
        self.assertIn('RING_COUNT', self.check([outer], intended=intended)['violations'])
        self.assertIn('VOID_COVERED', self.check([outer], intended=intended)['violations'])
        self.assertIn('ORIENTATION', self.check([outer, hole[::-1]], intended=intended)['violations'])
        self.assertEqual(self.check([outer, hole], intended=intended,
                                    deviation=1.01 * TAU)['violations'], ['DEVIATION'])
        self.assertIn('DEVIATION', self.check([outer, hole], intended=intended,
                                              deviation=math.nan)['violations'])
        away = [outer + (100, 0), hole + (100, 0)]
        self.assertEqual(set(self.check(away, intended=away)['violations']), {'OUTSIDE_MATERIAL'})
        crossing = outer * (1.0, 1.2)
        self.assertEqual(self.check([crossing, hole], intended=[crossing, hole])['clearance_mm'], 0.0)
        small = outer * 0.1                                   # the hole is no longer inside it
        self.assertIn('NESTING', self.check([small, hole], intended=intended)['violations'])

    def test_boundary_clearance_is_a_segment_distance(self):
        ring = np.array(box(0, 0, 1, 1), float)
        self.assertEqual(pn.boundary_clearance([ring + (2.5, 0.3)], [ring], 2.0), 1.5)
        self.assertEqual(pn.boundary_clearance([ring + (9, 0)], [ring], 2.0), math.inf)
        self.assertEqual(pn.boundary_clearance([ring + (0.5, 0.5)], [ring], 2.0), 0.0)


class PreservationTests(unittest.TestCase):
    """MATH-10 output and the GEOMETRY-REPAIR / -INTEGRATION behaviour are unchanged."""

    def test_random_sections_are_bitwise_math10(self):
        rng = np.random.default_rng(20261206)
        accepted = 0
        for _ in range(40):
            k = int(rng.integers(5, 60))
            angles = np.sort(rng.uniform(0, 2 * np.pi, k))
            radii = rng.uniform(2.0, 10.0, k)
            ring = np.c_[radii * np.cos(angles), radii * np.sin(angles)]
            hole = 0.8 * np.c_[np.cos(angles[::4]), np.sin(angles[::4])][::-1]
            rings = [ring] + ([hole] if len(hole) >= 3 else [])
            for d in (0.1, 0.35, 0.9):
                stats, again = {}, {}
                try:
                    want = offset(rings, d, stats=stats)
                except ContourTopologyError:
                    continue
                normalizer = pn.PerimeterNormalizer()
                got = offset(rings, d, normalizer=normalizer, stats=again)
                self.assertTrue(bitwise(got, want))
                self.assertEqual((stats, normalizer.events), (again, []))
                accepted += 1
        self.assertGreater(accepted, 60)

    def test_zero_offset_and_empty_input(self):
        normalizer = pn.PerimeterNormalizer()
        ring = [box(0, 0, 4, 4)]
        self.assertTrue(bitwise(offset(ring, 0.0), offset(ring, 0.0, normalizer=normalizer)))
        self.assertEqual(po.offset_rings([], D, TAU, normalizer=normalizer), [])

    def test_geometry_integration_is_untouched(self):
        catalogue = {r['rule'] for r in gi.knowledge_records()}
        self.assertFalse(catalogue & set(pn.RULE_IDS))
        mesh = trimesh.creation.box((4, 4, 1))
        for mode in gi.MODES:
            self.assertNotIn('perimeter_normalization', gi.prepare(mesh, mode).planar_kwargs())


class SlicerTests(unittest.TestCase):
    W, H = 0.4, 0.5

    @staticmethod
    def prism(ring, height, cap=None):
        """Right prism; ``cap``: the triangulation of a non-convex ring."""
        n = len(ring)
        cap = [(0, i, i + 1) for i in range(1, n - 1)] if cap is None else cap
        vertices = [(*p, 0.0) for p in ring] + [(*p, height) for p in ring]
        faces = [(a, c, b) for a, b, c in cap] + [(n + a, n + b, n + c) for a, b, c in cap]
        for i in range(n):
            j = (i + 1) % n
            faces += [(i, j, n + j), (i, n + j, n + i)]
        return trimesh.Trimesh(vertices, faces, process=False)

    def slice(self, mesh, **kw):
        kw.setdefault('perimeter_placement', slicer.PERIMETER_HALF_WIDTH_INSET)
        return slicer.generate_planar_segments(mesh, layer_height=self.H, line_width=self.W,
                                               path_step_mm=5.0, return_alignment=True, **kw)

    def test_end_to_end_with_infill(self):
        ring = material(chamfer(2e-7))                         # tau of this mesh: 2.04e-6
        mesh = self.prism(ring, 1.0)
        with self.assertRaises(po.PerimeterOffsetError) as ctx:
            self.slice(mesh)
        self.assertEqual(ctx.exception.diagnostics[0]['code'], pn.ELIGIBLE_CODE)
        normalizer = pn.PerimeterNormalizer()
        segments, alignment = self.slice(mesh, perimeter_normalization=normalizer)
        self.assertEqual([(e['layer'], e['status']) for e in normalizer.events],
                         [(0, pn.ACCEPTED), (1, pn.ACCEPTED)])
        self.assertEqual(normalizer.counts['sections'], 2)
        self.assertEqual([x['output_rings'] for x in alignment['perimeter']['layers']], [1, 1])
        for layer in (0, 1):
            path = [np.array([(p.x, p.y) for p in s.points]) for s in segments
                    if s.kind == 'external_perimeter' and s.layer_id == layer]
            perimeter = np.concatenate(path)
            fill = np.concatenate([np.array([(p.x, p.y) for p in s.points]) for s in segments
                                   if s.kind == 'infill' and s.layer_id == layer])
            a, b = perimeter[:-1], perimeter[1:]
            keep = np.any(a != b, axis=1)
            distance = [float(pn._point_segment(p, a[keep], b[keep]).min()) for p in fill]
            self.assertGreaterEqual(min(distance), self.W - 1e-5)
            self.assertTrue(all(pn._contains([ring], p) for p in fill))
        e = [p.e for s in segments if s.extruding for p in s.points]
        self.assertTrue(all(math.isfinite(x) for x in e) and e == sorted(e))

    def test_default_and_valid_sections_are_unchanged(self):
        mesh = trimesh.creation.box((20, 12, 1.0))
        plain, _ = self.slice(mesh)
        normalizer = pn.PerimeterNormalizer()
        normalized, _ = self.slice(mesh, perimeter_normalization=normalizer)
        self.assertEqual([(s.kind, s.points) for s in plain],
                         [(s.kind, s.points) for s in normalized])
        self.assertEqual(normalizer.to_json()['counts'], {'exact_duplicates': 0, 'sections': 2})

    def test_boundary_placement_is_refused(self):
        mesh = trimesh.creation.box((5, 5, 1.0))
        with self.assertRaises(ValueError):
            self.slice(mesh, perimeter_placement=slicer.PERIMETER_BOUNDARY,
                       perimeter_normalization=pn.PerimeterNormalizer())

    def test_rejection_names_the_layer(self):
        gap = 2 * D + 1e-6                                   # an inset neck of 0.45 tau
        low, high = 5 - gap / 2, 5 + gap / 2
        neck = [(0, 0), (10, 0), (10, low), (12, low), (12, 0), (22, 0), (22, 10), (12, 10),
                (12, high), (10, high), (10, 10), (0, 10)]
        cap = [(0, 1, 2), (0, 2, 9), (0, 9, 10), (0, 10, 11), (5, 6, 7), (5, 7, 8), (5, 8, 3),
               (5, 3, 4), (2, 3, 8), (2, 8, 9)]
        mesh = self.prism(neck, 1.0, cap)
        self.assertTrue(mesh.is_watertight)
        plain = codes(lambda: self.slice(mesh))
        normalizer = pn.PerimeterNormalizer()
        with self.assertRaises(po.PerimeterOffsetError) as ctx:
            self.slice(mesh, perimeter_normalization=normalizer)
        got = ctx.exception.diagnostics
        self.assertEqual({d['layer'] for d in got}, {0})
        self.assertEqual(sorted({d['code'] for d in got}),
                         sorted(plain + ['PERIMETER_NORMALIZATION_NOT_ELIGIBLE']))
        event, = normalizer.events
        self.assertEqual((event['layer'], event['slice_z_mm'], event['status']),
                         (0, 0.25, pn.REJECTED))


    def test_batch_flag(self):
        """batch_slice.py --perimeter-normalization; without the flag nothing is added."""
        spec = importlib.util.spec_from_file_location('batch_slice', REPO / 'batch_slice.py')
        batch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(batch)
        ring = material(chamfer(5e-7)) - (20.2, 12.2)     # the cut corner at 0: exact in float32
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            stl = tmp / 'chamfer.stl'
            self.prism(ring, 0.75).export(stl)

            def run(*flags):
                out = tmp / f'out{len(list(tmp.glob("out*")))}'
                argv = ['batch_slice.py', str(stl), '--layer-height', '0.4', '--geometry-mode',
                        'robust', '--out-root', str(out), *flags]
                cwd = os.getcwd()
                try:
                    os.chdir(REPO)
                    with mock.patch.object(sys, 'argv', argv), \
                            mock.patch.object(sys, 'path', list(sys.path)), \
                            contextlib.redirect_stdout(io.StringIO()):
                        code = batch.main()
                finally:
                    os.chdir(cwd)
                folder, = out.iterdir()
                with (folder / 'models.csv').open(encoding='utf-8') as f:
                    row, = csv.DictReader(f)
                return code, folder, row

            code, folder, row = run()
            self.assertEqual((code, row['section_codes']), (1, pn.ELIGIBLE_CODE))
            self.assertFalse([k for k in row if k.startswith('perimeter_') and k != 'perimeter_mm'])
            self.assertNotIn('perimeter_normalization', json.loads((folder / 'run.json').read_text()))
            self.assertFalse((folder / '001_chamfer' / 'perimeter_normalization.json').exists())
            code, folder, row = run('--perimeter-normalization')
            self.assertEqual((code, row['status'], row['section_validity']),
                             (0, 'SLICED_GEOMETRY_ONLY', 'VALID'))
            self.assertEqual((row['perimeter_sections_normalized'], row['perimeter_vertices_removed'],
                              row['perimeter_sections_rejected']), ('2', '2', '0'))
            self.assertGreater(float(row['infill_mm']), 0.0)
            record = json.loads((folder / '001_chamfer' / 'perimeter_normalization.json').read_text())
            self.assertEqual(record['record']['policy_sha256'],
                             pn.PerimeterNormalizationPolicy().sha256())


class RecordTests(unittest.TestCase):
    def normalizer(self):
        normalizer = pn.PerimeterNormalizer()
        offset([material(chamfer(0.5 * TAU)), box(30, 0, 50, 0.3)], normalizer=normalizer.at(4, 0.9))
        gap = 2 * D + 0.5 * TAU
        wall = [box(0, 0, 40, 20), box(4, 4, 8, 8, True), box(8 + gap, 4, 12, 8, True)]
        self.assertIsNotNone(codes(lambda: offset(wall, normalizer=normalizer.at(5, 1.1))))
        return normalizer

    def test_record(self):
        record = self.normalizer().to_json()
        self.assertEqual((record['contract'], record['version']), (pn.RECORD_CONTRACT, pn.VERSION))
        self.assertEqual((record['counts']['sections'], record['counts']['sections_normalized'],
                          record['counts']['sections_rejected']), (2, 1, 1))
        self.assertLessEqual(record['max_deviation_mm'], TAU)
        self.assertGreater(record['min_clearance_margin_mm'], -1e-12)
        self.assertEqual(record['physical_status'], 'NOT_QUALIFIED')

    def test_policy(self):
        policy = pn.PerimeterNormalizationPolicy()
        self.assertEqual(policy.sha256(), gk.parameters_sha256(policy.to_json()))
        other = pn.PerimeterNormalizationPolicy(residual_edges=False)
        self.assertNotEqual(policy.sha256(), other.sha256())
        for bad in ({'residual_edges': 1}, {'clearance_allowance_ulps': -1},
                    {'clearance_allowance_ulps': 1.5}, {'clearance_allowance_ulps': True}):
            with self.assertRaises(ValueError):
                pn.PerimeterNormalizer(pn.PerimeterNormalizationPolicy(**bad))

    def test_knowledge_store(self):
        record = self.normalizer().to_json()
        items = pn.observations(record, model='fixture', mode='robust')
        self.assertEqual(sorted((o['rule_id'], o['outcome']) for o in items), sorted([
            (pn.RESIDUAL_EDGE, pn.ACCEPTED), (pn.CERTIFICATE, pn.ACCEPTED),
            (pn.TOPOLOGY_CHANGE, pn.REPORTED), (pn.AMBIGUOUS_CONTACT, pn.REJECTED)]))
        with tempfile.TemporaryDirectory() as tmp:
            with gk.GeometryKnowledgeStore(Path(tmp) / 'run_local.sqlite') as store:
                store.register_rules(gi.knowledge_records(), 'GI')
                self.assertEqual(store.register_rules(pn.knowledge_records(), pn.INTRODUCED_BY),
                                 {'inserted': len(pn.RULES), 'unchanged': 0})
                digest = store.register_parameters(pn.POLICY_KIND, record['policy'],
                                                   expected_sha256=record['policy_sha256'])
                for expected in (len(items), 0):              # repeated evidence adds nothing
                    added = sum(store.add_observation(task='T', source_ref='S', **o) for o in items)
                    self.assertEqual(added, expected)
                self.assertEqual(len(store.find(policy_sha256=digest, outcome=pn.REJECTED)), 1)
                changed = [{**pn.knowledge_records()[0], 'tolerance': 'other'}]
                with self.assertRaises(gk.KnowledgeStoreError):
                    store.register_rules(changed, pn.INTRODUCED_BY)


if __name__ == '__main__':
    unittest.main()
