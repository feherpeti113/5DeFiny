"""TASK-SOURCE-FIX-01 (EVAL-CACHE-01): exact cache identity of the TASK-04 PathPointEvaluator.

Independent expectations: a cache-disabled evaluator on the same machine/world (its verdict
does not depend on the key) and decision boundaries located by bisection with it. On the
former 1e-6 mm quantised key these tests fail (cached SAFE for an UNREACHABLE / colliding
point, another request's local_xyz, NaN/Inf cached under a key).
"""

import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    import numpy as np
    from core.machine import machine_profiles as mp
    from core.machine import path_point_evaluator as ppe

UP = (0.0, 0.0, 1.0)
PROFILES = ('legacy', 'config-v1.2')
# world / machine fingerprints recorded before this task (STABILIZE-01 P1, M16 test pins)
PINNED = {'legacy': {'world': '6d8f4e74d4bd442fc3f5'},
          'config-v1.2': {'world': '66edf433018d5d1aa76e', 'machine': 'c69fab729cff2435e904'}}
_PROFILES = {}


def profile(name):
    if name not in _PROFILES:
        _PROFILES[name] = mp.load_active_profile(name)
    return _PROFILES[name]


def evaluator(name, cache=True, bridge=None, **kw):
    kw.setdefault('declared_absent', ppe.GEOMETRY_COMPONENTS)
    p = profile(name)
    return ppe.PathPointEvaluator(p.fresh_machine(), p.world, use_cache=cache, bridge=bridge, **kw)


def bisect(status, lo, hi):
    slo, shi = status(lo), status(hi)
    assert slo != shi, (lo, hi, slo)
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if not lo < mid < hi:
            break
        lo, hi = (mid, hi) if status(mid) == slo else (lo, mid)
    return lo, hi


class ExactIdentityTest(unittest.TestCase):
    def test_exact_repeat_hits_and_matches_fresh(self):
        for name in PROFILES:
            ev, fresh = evaluator(name), evaluator(name, cache=False)
            req = ppe.EvaluationRequest((12.0, -7.0, 3.0), ppe.normal_from_angles(8.0, 200.0),
                                        source='a', layer_id=1)
            first, again = ev.evaluate(req), ev.evaluate(
                ppe.EvaluationRequest(req.local_xyz, req.normal, source='b', layer_id=2))
            self.assertFalse(first.from_cache)
            self.assertTrue(again.from_cache, name)
            self.assertEqual(again.meta['source'], 'b')          # metadata is the request's
            self.assertEqual(again.cache_key, first.cache_key)
            self.assertEqual(len(first.cache_key), 64)
            expected = fresh.evaluate(req).comparable()
            got = first.comparable()
            self.assertEqual(got, expected)

    def test_distinct_floats_in_old_bucket_miss(self):
        for name in PROFILES:
            ev, fresh = evaluator(name), evaluator(name, cache=False)
            x = 10.0
            others = (x + 4e-7, x - 4e-7, math.nextafter(x, math.inf)
                      if hasattr(math, 'nextafter') else x + 2 ** -49)
            base = ev.evaluate(ppe.EvaluationRequest((x, 5.0, 0.5), UP))
            for value in others:
                req = ppe.EvaluationRequest((value, 5.0, 0.5), UP)
                got = ev.evaluate(req)
                self.assertFalse(got.from_cache, (name, value))
                self.assertNotEqual(got.cache_key, base.cache_key)
                self.assertEqual(got.local_xyz, req.local_xyz)
                self.assertEqual(got.comparable(), fresh.evaluate(req).comparable())

    def test_signed_zero_distinct_and_documented_equivalences(self):
        ev = evaluator('config-v1.2')
        plus = ev.evaluate(ppe.EvaluationRequest((0.0, 5.0, 0.5), UP))
        minus = ev.evaluate(ppe.EvaluationRequest((-0.0, 5.0, 0.5), UP))
        self.assertFalse(minus.from_cache)
        self.assertNotEqual(plus.cache_key, minus.cache_key)
        self.assertEqual(math.copysign(1.0, minus.local_xyz[0]), -1.0)
        # same float64 values -> same evaluation: ints are converted exactly like the solver
        ints = ev.evaluate(ppe.EvaluationRequest((20, 5, 1), (0, 0, 1)))
        floats = ev.evaluate(ppe.EvaluationRequest((20.0, 5.0, 1.0), UP))
        self.assertTrue(floats.from_cache)
        self.assertEqual(ints.cache_key, floats.cache_key)
        # the result depends on the normal only through n/|n| as the evaluation computes it
        scaled = ev.evaluate(ppe.EvaluationRequest((20.0, 5.0, 1.0), (0.0, 0.0, 2.0)))
        self.assertTrue(scaled.from_cache)
        self.assertEqual(scaled.meta['surface_normal'], (0.0, 0.0, 2.0))


class DecisionBoundaryTest(unittest.TestCase):
    def check_boundary(self, name, make, lo, hi, material=None):
        fresh = evaluator(name, cache=False)
        a, b = bisect(lambda v: fresh.evaluate(make(v), material).status, lo, hi)
        self.assertEqual(round(a, 6), round(b, 6))      # one bucket of the former key
        truth = {v: fresh.evaluate(make(v), material).status for v in (a, b)}
        self.assertNotEqual(truth[a], truth[b])
        for first, second in ((a, b), (b, a)):
            ev = evaluator(name)
            ev.evaluate(make(first), material)
            got = ev.evaluate(make(second), material)
            self.assertFalse(got.from_cache, (name, first, second))
            self.assertEqual(got.status, truth[second], (name, first.hex(), second.hex()))
        return truth

    def test_actuator_limit_boundary_both_profiles(self):
        for name in PROFILES:
            truth = self.check_boundary(
                name, lambda z: ppe.EvaluationRequest((0.0, 0.0, z), UP), 0.0, 1000.0)
            self.assertIn(ppe.SAFE, truth.values())
            self.assertIn(ppe.UNREACHABLE, truth.values())

    def test_head_z_offset_boundary_v1_2(self):
        truth = self.check_boundary(
            'config-v1.2', lambda nz: ppe.EvaluationRequest((20.0, 0.0, 0.5), UP, nozzle_z=nz),
            0.0, 0.01)
        self.assertEqual(sorted(truth.values()), [ppe.COLLISION, ppe.SAFE])

    def test_material_collision_boundary_legacy(self):
        material = ppe.MaterialState([((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0))])
        truth = self.check_boundary(
            'legacy', lambda v: ppe.EvaluationRequest((v, 0.0, 0.0), UP), 0.0, 60.0, material)
        self.assertEqual(sorted(truth.values()), [ppe.COLLISION, ppe.SAFE])


class ContextInvalidationTest(unittest.TestCase):
    def test_material_previous_state_and_nozzle_changes_miss(self):
        for name in PROFILES:
            ev = evaluator(name)
            st = ppe.MachineState.from_machine(profile(name).fresh_machine())
            m1 = ppe.MaterialState([((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0))])
            cases = [
                (ppe.EvaluationRequest((0.5, 0.0, 0.0), UP), m1),
                (ppe.EvaluationRequest((0.5, 0.0, 0.0), UP),
                 ppe.MaterialState([((-1.0, 0.0, 8.0 + 3e-7), (1.0, 0.0, 8.0))])),
                (ppe.EvaluationRequest((0.5, 0.0, 0.0), UP),
                 ppe.MaterialState([((1.0, 0.0, 8.0), (-1.0, 0.0, 8.0))])),
                (ppe.EvaluationRequest((20.0, 0.0, 0.5), UP, nozzle_z=3e-7), None),
                (ppe.EvaluationRequest((15.0, 0.0, 0.5), UP, previous_state=st), None),
                (ppe.EvaluationRequest((15.0, 0.0, 0.5), UP, previous_state=ppe.MachineState(
                    st.motors, (st.head_world[0] + 3e-7,) + tuple(st.head_world[1:]))), None),
            ]
            keys = set()
            for req, material in cases:
                got = ev.evaluate(req, material)
                self.assertFalse(got.from_cache, (name, req))
                keys.add(got.cache_key)
                fresh = evaluator(name, cache=False).evaluate(req, material)
                self.assertEqual(got.comparable(), fresh.comparable())
            self.assertEqual(len(keys), len(cases))

    def test_context_profile_world_and_options_change_the_key(self):
        req = ppe.EvaluationRequest((10.0, 5.0, 0.5), UP)
        shared = ppe.MeshpointLimitsBridge()
        keys = {}
        for label, ev in (
                ('legacy', evaluator('legacy', bridge=shared)),
                ('v1.2', evaluator('config-v1.2', bridge=shared)),
                ('v1.2 required', evaluator('config-v1.2', bridge=shared,
                                            required_components=('head',))),
                ('v1.2 not declared', evaluator('config-v1.2', bridge=shared,
                                                declared_absent=()))):
            got = ev.evaluate(req)
            self.assertFalse(got.from_cache, label)
            keys[label] = got.cache_key
        self.assertEqual(len(set(keys.values())), len(keys))

    def test_cache_disabled_agrees(self):
        for name in PROFILES:
            on, off = evaluator(name), evaluator(name, cache=False)
            for req in (ppe.EvaluationRequest((10.0, 5.0, 0.5), UP),
                        ppe.EvaluationRequest((40.0, 40.0, 2.0), ppe.normal_from_angles(9.0, 45.0)),
                        ppe.EvaluationRequest((0.0, 0.0, 400.0), UP)):
                first, again, ref = on.evaluate(req), on.evaluate(req), off.evaluate(req)
                self.assertTrue(again.from_cache)
                self.assertEqual(first.comparable(), ref.comparable())
                self.assertEqual(again.comparable(), ref.comparable())
                self.assertFalse(off.evaluate(req).from_cache)


class NonFiniteTest(unittest.TestCase):
    def test_nonfinite_requests_are_invalid_without_key_or_cache(self):
        for name in PROFILES:
            ev = evaluator(name)
            st = ppe.MachineState.from_machine(profile(name).fresh_machine())
            bad = [
                ppe.EvaluationRequest((math.nan, 0.0, 0.0), UP),
                ppe.EvaluationRequest((0.0, math.inf, 0.0), UP),
                ppe.EvaluationRequest((0.0, 0.0, 0.5), (0.0, -math.inf, 1.0)),
                ppe.EvaluationRequest((0.0, 0.0, 0.5), (0.0, 0.0, 0.0)),
                ppe.EvaluationRequest((0.0, 0.0, 0.5), UP, nozzle_z=math.nan),
                ppe.EvaluationRequest((15.0, 0.0, 0.5), UP, previous_state=ppe.MachineState(
                    (math.nan,) + tuple(st.motors[1:]), st.head_world)),
                ppe.EvaluationRequest((15.0, 0.0, 0.5), UP, previous_state=ppe.MachineState(
                    st.motors, (-math.inf,) + tuple(st.head_world[1:]))),
            ]
            for req in bad:
                for _ in range(2):
                    got = ev.evaluate(req)
                    self.assertEqual((got.status, got.kinematic_status),
                                     (ppe.UNKNOWN, ppe.INVALID_INPUT), (name, req))
                    self.assertEqual(got.cache_key, '')
                    self.assertFalse(got.from_cache)
                with self.assertRaises(ValueError):
                    ev.cache_key(req)
            self.assertEqual(len(ev.bridge.results), 0)
            self.assertEqual(ev.bridge.hits, 0)


class PersistenceAndResourceTest(unittest.TestCase):
    def test_round_trip_old_namespace_and_tampered_store(self):
        req = ppe.EvaluationRequest((10.0, 5.0, 0.5), UP)
        with tempfile.TemporaryDirectory() as tmp:
            ev = evaluator('config-v1.2')
            first = ev.evaluate(req)
            path = ev.bridge.save_jsonl(Path(tmp) / 'b.jsonl')
            lines = path.read_text(encoding='utf-8').splitlines()
            self.assertEqual(json.loads(lines[0])['cache_key_version'], ppe.CACHE_KEY_VERSION)
            restored = ppe.MeshpointLimitsBridge()
            self.assertEqual(restored.load_jsonl(path), 1)
            self.assertTrue(evaluator('config-v1.2', bridge=restored).evaluate(req).from_cache)
            old = Path(tmp) / 'old.jsonl'
            old.write_text('\n'.join([json.dumps({'rules_version': ppe.RULES_VERSION,
                                                  'count': 1})] + lines[1:]) + '\n',
                           encoding='utf-8')
            self.assertEqual(ppe.MeshpointLimitsBridge().load_jsonl(old), 0)
            # an edited store entry (another point under this key) is never served
            row = json.loads(lines[1])
            row['local_xyz'] = [10.0 + 4e-7, 5.0, 0.5]
            row['status'] = ppe.SAFE if first.status != ppe.SAFE else ppe.COLLISION
            edited = Path(tmp) / 'edited.jsonl'
            edited.write_text(lines[0] + '\n' + json.dumps(row) + '\n', encoding='utf-8')
            tampered = ppe.MeshpointLimitsBridge()
            self.assertEqual(tampered.load_jsonl(edited), 1)
            got = evaluator('config-v1.2', bridge=tampered).evaluate(req)
            self.assertFalse(got.from_cache)
            self.assertEqual(got.comparable(), first.comparable())

    def test_bounded_by_distinct_valid_requests(self):
        ev = evaluator('legacy')
        reqs = [ppe.EvaluationRequest((float(i), 2.0, 0.5), UP) for i in range(12)]
        for _ in range(3):
            for req in reqs:
                ev.evaluate(req)
            ev.evaluate(ppe.EvaluationRequest((math.nan, 0.0, 0.0), UP))
        self.assertEqual(len(ev.bridge.results), len(reqs))
        self.assertEqual(ev.computed, len(reqs) + 3)        # 12 fresh + 3 invalid (uncached)
        self.assertEqual(ev.bridge.hits, 2 * len(reqs))

    def test_global_fingerprints_unchanged(self):
        for name, pins in PINNED.items():
            p = profile(name)
            self.assertEqual(ppe.world_fingerprint(p.world), pins['world'])
            if 'machine' in pins:
                self.assertEqual(ppe.machine_config_fingerprint(p.machine), pins['machine'])


CHILD_CASES = ('ExactIdentityTest', 'DecisionBoundaryTest', 'ContextInvalidationTest',
               'NonFiniteTest', 'PersistenceAndResourceTest')


class ActiveEvaluatorCacheIdentityTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_evaluator_cache_identity(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveEvaluatorCacheIdentityTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveEvaluatorCacheIdentityTests, CHILD_CASES)
