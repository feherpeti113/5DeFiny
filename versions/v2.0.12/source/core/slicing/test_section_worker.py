"""ADAPT-01.6: sections computed in another process are the same sections and can be stopped; the
faster exact predicates give what the plain fractions give."""
import json
import math
import pickle
import random
import threading
import time
import unittest
from fractions import Fraction
from unittest import mock

import numpy as np

from core.slicing import geometry_arrangement as ga
from core.slicing import geometry_integration as gi
from core.slicing import interrupt
from core.slicing import planar_contours as pc
from core.slicing import reference_plane_slicing as rps
from core.slicing import section_corrections as sc
from core.slicing import section_service as ss
from core.slicing import section_worker as sw
from core.slicing import test_contour_graph as tg
from core.slicing import test_section_service as ts

MANY = tg.solid(*(tg.box(i, 0, i + 1.5, 40) for i in range(40)),
                *(tg.box(0, i + .25, 60, i + 1.5) for i in range(35)))        # 2800 crossings
HELD = threading.Event                                             # never set: still wanted


def request(mesh, z, mode=gi.ROBUST, **changes):
    prep = gi.prepare(mesh, mode)
    md = prep.mesh_data()
    plane = rps.ReferencePlane.make(1, changes.pop('tilt', 0.0), z, md.pivot_xy)
    return sw.SectionRequest(md, plane, **{
        'mode': mode, 'policy': None, 'corrections': sc.AUTOMATIC, 'max_tilt_deg': 30.0,
        **changes})


def same(test, one, other):
    """Bit for bit the same outcome."""
    test.assertEqual((one.status, one.reason, one.codes, one.corrected),
                     (other.status, other.reason, other.codes, other.corrected))
    test.assertEqual(json.dumps([one.evidence(), one.validity], sort_keys=True),
                     json.dumps([other.evidence(), other.validity], sort_keys=True))
    for a, b in ((one.section, other.section), (one.original, other.original)):
        test.assertEqual(a.summary(), b.summary())
        test.assertEqual([(c.points.tobytes(), c.points_2d.tobytes(), c.closed, c.length_mm,
                           c.area_mm2, c.nesting_depth) for c in a.contours],
                         [(c.points.tobytes(), c.points_2d.tobytes(), c.closed, c.length_mm,
                           c.area_mm2, c.nesting_depth) for c in b.contours])


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.worker = sw.SectionWorker()
        self.addCleanup(self.worker.kill)

    def test_the_outcome_is_the_one_of_the_service(self):
        cases = [(ts.CLEAN, 1.0, gi.ROBUST), (ts.CLEAN, 1.0, gi.LEGACY), (ts.CLEAN, 50.0, gi.ROBUST),
                 (ts.FOLDED, 1.0, gi.ROBUST), (ts.WALL, 1.0, gi.ROBUST),
                 (ts.OVERLAP, 1.0, gi.ROBUST), (ts.STEP, 2.0, gi.ROBUST)]
        seen = set()
        for mesh, z, mode in cases:
            asked = request(mesh, z, mode)
            here, there = asked.compute(), self.worker.compute(asked, HELD())
            same(self, here, there)
            seen.add((here.status, here.corrected, here.reason))
        self.assertTrue({(ss.VALID, False, None), (ss.VALID, True, None),
                         (ss.EMPTY, False, None)} < seen)
        self.assertIn(gi.AMBIGUOUS_MATERIAL, {reason for _, _, reason in seen})
        self.assertEqual(self.worker.started, 1)              # one process for all of them

    def test_a_request_is_stopped_and_the_process_goes_on(self):
        slow, dropped, ended = request(MANY, 1.0), threading.Event(), []
        warm = request(ts.CLEAN, 1.0)
        self.worker.compute(warm, HELD())

        def run():
            try:
                self.worker.compute(slow, dropped)
            except interrupt.Interrupted:
                ended.append(time.perf_counter())
        thread = threading.Thread(target=run)
        thread.start()
        time.sleep(0.4)
        asked = time.perf_counter()
        dropped.set()
        thread.join(30)
        self.assertEqual(len(ended), 1)                       # neither an outcome nor an error
        self.assertLess(ended[0] - asked, 5.0)
        same(self, warm.compute(), self.worker.compute(warm, HELD()))
        self.assertEqual(self.worker.started, 1)
        dropped.set()
        with self.assertRaises(interrupt.Interrupted):
            self.worker.compute(warm, dropped)                # not even begun

    def test_a_dead_process_is_an_error_and_then_replaced(self):
        asked = request(ts.CLEAN, 1.0)
        self.worker.compute(asked, HELD())
        slow = request(MANY, 1.0)
        timer = threading.Timer(0.4, self.worker.kill)
        timer.start()
        with self.assertRaisesRegex(sw.SectionWorkerError, 'leállt'):
            self.worker.compute(slow, HELD())
        same(self, asked.compute(), self.worker.compute(asked, HELD()))
        self.assertEqual(self.worker.started, 2)

    def test_a_program_error_comes_back_with_its_traceback(self):
        wrong = request(ts.CLEAN, 1.0)
        object.__setattr__(wrong, 'mode', 'nincs ilyen mód')
        with self.assertRaises(sw.SectionWorkerError) as caught:
            self.worker.compute(wrong, HELD())
        self.assertIn('nincs ilyen mód', '\n'.join(caught.exception.trace))
        right = request(ts.CLEAN, 1.0)
        same(self, right.compute(), self.worker.compute(right, HELD()))
        self.assertEqual(self.worker.started, 1)

    def test_kill_leaves_no_process(self):
        self.worker.compute(request(ts.CLEAN, 1.0), HELD())
        process = self.worker._process
        self.worker.kill()
        self.assertIsNotNone(process.poll())
        self.worker.kill()                                    # again: nothing to do

    def test_the_process_ends_with_the_one_that_asks(self):
        self.worker.compute(request(ts.CLEAN, 1.0), HELD())
        process = self.worker._process
        self.worker._connection.close()
        self.assertEqual(process.wait(10), 0)


class InterruptTests(unittest.TestCase):
    def test_an_interrupted_section_is_not_kept(self):
        asked, cache, left = request(ts.OVERLAP, 1.0), ss.SectionCache(), [5]

        def hook():
            left[0] -= 1
            if not left[0]:
                raise interrupt.Interrupted
        with self.assertRaises(interrupt.Interrupted), interrupt.checked_by(hook):
            asked.compute(cache)
        self.assertEqual(len(cache), 0)
        interrupt.check()                                     # the hook is gone
        self.assertEqual(asked.compute(cache).status, ss.UNRESOLVED)
        self.assertEqual(len(cache), 1)

    def test_every_part_of_the_section_code_can_be_stopped(self):
        """Wherever it stops, the same request then gives the same outcome."""
        asked, calls = request(ts.OVERLAP, 1.0), [0]

        def count():
            calls[0] += 1
        with interrupt.checked_by(count):
            whole = asked.compute()
        self.assertGreater(calls[0], 20)
        for stop in np.linspace(1, calls[0], 12).astype(int).tolist():
            left = [stop]

            def hook():
                left[0] -= 1
                if not left[0]:
                    raise interrupt.Interrupted
            with self.assertRaises(interrupt.Interrupted), interrupt.checked_by(hook):
                asked.compute()
            same(self, whole, asked.compute())

    def test_threads_share_the_cache(self):
        cache, outcome = ss.SectionCache(max_entries=8), request(ts.CLEAN, 1.0).compute()
        errors = []

        def use(base):
            try:
                for i in range(200):
                    cache.put(f'{base}-{i % 10}', outcome)
                    cache.get(f'{(base + 1) % 4}-{i % 10}')
            except Exception as exc:
                errors.append(exc)
        threads = [threading.Thread(target=use, args=(k,)) for k in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual((errors, len(cache)), ([], 8))

    def test_the_mesh_is_sent_as_it_is(self):
        asked = request(ts.FOLDED, 1.0)
        copy = pickle.loads(pickle.dumps(asked.mesh_data))
        self.assertEqual(copy.representation_sha256, asked.mesh_data.representation_sha256)
        self.assertEqual(copy.vertices.tobytes(), asked.mesh_data.vertices.tobytes())


def exact(point):
    return tuple(Fraction(v) for v in point)


class ExactTests(unittest.TestCase):
    """Against the plain definition in fractions, with many exact zeros and near misses."""

    def setUp(self):
        self.random = random.Random(16)

    def number(self, scale=1.0):
        r = self.random
        return r.choice([r.uniform(-9, 9), r.randint(-4, 4) * 0.1, float(r.randint(-4, 4)),
                         r.randint(-4, 4) + r.choice([-1, 1]) * 2.0 ** -50, 0.0]) * scale

    def test_turn(self):
        zeros = 0
        for k in range(20000):
            scale = 10.0 ** self.random.randint(-9, 6)
            a, b, c = ((self.number(scale), self.number(scale)) for _ in range(3))
            if k % 2:
                t = self.random.choice([0.0, 0.5, 1.0, self.random.uniform(-1, 2)])
                c = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            (ax, ay), (bx, by), (cx, cy) = map(exact, (a, b, c))
            want = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
            zeros += want == 0
            self.assertEqual(pc._turn(a, b, c), (want > 0) - (want < 0))
        self.assertGreater(zeros, 2000)

    def test_ray_casting(self):
        some = 0
        for _ in range(60):
            points = [(self.number(), self.number()) for _ in range(40)]
            pair = lambda: self.random.sample(points, 2)
            lines = [pair() for _ in range(25)]
            third = Fraction(1, 3)
            split = [(tuple(p + third * (q - p) for p, q in zip(exact(a), exact(b))), exact(b),
                      self.random.choice([-2, -1, 1, 3])) for a, b in (pair() for _ in range(15))]
            caster = ga._RayCaster(split, lines)
            every = split + [(exact(a), exact(b), 1) for a, b in lines]
            for rotate in (False, True):
                for _ in range(25):
                    (ax, ay), (bx, by), _ = self.random.choice(every)
                    x, y = self.random.choice([((ax + bx) / 2, (ay + by) / 2), (ax, by), (bx, by)])
                    skip = self.random.choice([None, self.random.randrange(len(every))])
                    want = 0
                    for k, (a, b, m) in enumerate(every):
                        if rotate:
                            a, b = (a[1], -a[0]), (b[1], -b[0])
                        if k != skip:
                            want += caster._contribution(a, b, m, x, y)
                    inner = skip is not None and skip < len(split)
                    self.assertEqual(caster.winding(
                        x, y, rotate, skip_exact=skip if inner else None,
                        skip_float=None if skip is None or inner else skip - len(split)), want)
                    some += want != 0
        self.assertGreater(some, 500)

    def test_nesting(self):
        rings = []
        for x in range(3):
            for k in range(1, 6):
                rings.append(np.array([(x * 20 + i * k, j * k) for i, j in (
                    (-1, -1), (1, -1), (1, 1), (-1, 1))], dtype=float))
        self.random.shuffle(rings)
        areas = [pc._shoelace(r) for r in rings]
        areas[0] = Fraction(areas[0])
        depths, parents = pc.nesting(rings, areas)
        for i, r in enumerate(rings):
            around = [j for j, o in enumerate(rings) if abs(areas[j]) > abs(areas[i])
                      and pc._inside(r[0] - o[0], o - o[0])]
            self.assertEqual(depths[i], len(around))
            self.assertEqual(parents[i], min(around, key=lambda j: abs(areas[j]), default=None))

    def test_the_same_ambiguous_section_is_analysed_once(self):
        square = lambda x, y: [((x, y), (x + 4., y)), ((x + 4., y), (x + 4., y + 4.)),
                               ((x + 4., y + 4.), (x, y + 4.)), ((x, y + 4.), (x, y))]
        overlap, shifted = square(0., 0.) + square(2., 2.), square(0., 0.) + square(2., 3.)
        ga._last.__dict__.clear()
        with mock.patch.object(ga, '_analyse', wraps=ga._analyse) as real:
            first, regions = ga.analyse(overlap, 1e-6), {}
            first['contacts'].clear()                        # the caller's own copy
            second = ga.analyse(list(overlap), 1e-6, regions=regions)
            self.assertEqual(real.call_count, 1)
            self.assertEqual(second['contacts'][ga.PROPER_CROSSING], 2)
            self.assertEqual(second['verdict'], ga.AMBIGUOUS_MATERIAL)
            again = {}
            ga._last.__dict__.clear()
            self.assertEqual(ga.analyse(overlap, 1e-6, regions=again), second)
            self.assertEqual(real.call_count, 2)
            self.assertEqual((again['winding'], again['cycles'], again['points'],
                              again['component_area']),
                             (regions['winding'], regions['cycles'], regions['points'],
                              regions['component_area']))
            for other in ((shifted, 1e-6), (shifted, 1e-7), (overlap, 1e-6)):
                n = real.call_count
                ga.analyse(*other)
                self.assertEqual(real.call_count, n + 1)     # one is kept, for equal input only
            n = real.call_count
            for _ in range(2):                               # an accepted one is not kept
                self.assertEqual(ga.analyse(square(0., 0.), 1e-6)['verdict'], ga.CONSISTENT)
            self.assertEqual(real.call_count, n + 2)
            self.assertEqual(ga.analyse(overlap, 1e-6, max_contacts=1)['verdict'],
                             ga.BUDGET_EXCEEDED)
        left = [3]

        def hook():
            left[0] -= 1
            if not left[0]:
                raise interrupt.Interrupted
        ga._last.__dict__.clear()
        with self.assertRaises(interrupt.Interrupted), interrupt.checked_by(hook):
            ga.analyse(overlap, 1e-6)
        self.assertFalse(ga._last.__dict__)
        self.assertTrue(math.isfinite(ga.analyse(overlap, 1e-6)['tolerance_mm']))


if __name__ == '__main__':
    unittest.main()
