"""TASK-02.7.6B.0: baseline / machine profile lock checks (read-only)."""
import hashlib
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    'task_02_07_06b_0_baseline', ROOT / 'scripts' / 'task_02_07_06b_0_baseline.py')
b0 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(b0)
SNAPSHOT = b0.BUNDLE / 'data' / 'requalification.sqlite'


class ProfileLockTest(unittest.TestCase):
    def test_profile_file_hash(self):
        self.assertEqual(b0.sha256(b0.PROFILE_JSON), b0.EXPECTED['profile_sha256'])

    def test_mandatory_parameters_in_loaded_model(self):
        checks, identity, _ = b0.check_parameters()
        bad = [c['id'] for c in checks if not c['pass']]
        self.assertEqual(bad, [])
        self.assertEqual(identity['machine_fingerprint'], b0.EXPECTED['machine_fingerprint'])
        self.assertEqual(identity['config_sha256'], b0.EXPECTED['profile_sha256'])


LOCK = b0.OUT / 'SOURCE_HASHES.json'


@unittest.skipUnless(LOCK.is_file(), 'a B.0 SOURCE_HASHES.json nincs meg')
class SourceReferenceTest(unittest.TestCase):
    """Durable checks: later tasks may add or change other files (VIS-01 did), so the
    whole tree is not required to stay at the B.0 state – only the lock record and the
    certification-relevant modules are."""

    def test_lock_record_reproduces_reference_digest(self):
        lock = json.loads(LOCK.read_text())
        ref = [f for f in lock['files'] if f['in_reference']]
        h = hashlib.sha256()
        for f in ref:                       # same order and formula as source_tree_digest
            h.update(f"{f['path']}\0{f['sha256']}\n".encode())
        self.assertEqual((h.hexdigest(), len(ref)),
                         (b0.EXPECTED['source_tree_digest'], b0.EXPECTED['source_tree_files']))

    def test_mapped_modules_unchanged_since_lock(self):
        lock = {f['path']: f['sha256'] for f in json.loads(LOCK.read_text())['files']}
        for name in b0.MAPPED:
            rel = b0._rel_module(name)
            self.assertEqual(b0.sha256(b0.ROOT / rel), lock[rel], rel)

    def test_geom_bound_v2_source_unchanged(self):
        path = b0.SOURCE / 'core' / 'machine' / 'motion_bound.py'
        self.assertEqual(b0.sha256(path), b0.GEOM_V2['motion_bound.py file sha256'])
        self.assertEqual(b0.literal_105_in_motion_bound(), [])


class DependencyMapTest(unittest.TestCase):
    def test_every_reference_resolves(self):
        dm = b0.build_dependency_map()
        self.assertEqual(dm['resolution_errors'], [])
        self.assertEqual(set(dm['modules']), set(b0.MAPPED))
        for block in dm['findings'].values():
            self.assertTrue(block['references'])
            for ref in block['references']:
                self.assertIsInstance(ref['line'], int)

    def test_ast_index_finds_methods(self):
        _, index = b0.ast_index(b0.MACHINE_DIR / 'motion_transition.py')
        self.assertIn('MotionChecker._check_head', index)


@unittest.skipUnless(SNAPSHOT.is_file(), 'a 02.7.6A.1 pillanatkép nincs meg')
class TieEdgeTest(unittest.TestCase):
    def test_tie_edges_are_tolerance_dependent(self):
        t = b0.tie_edges(SNAPSHOT)
        self.assertEqual(t['records'], 331)
        self.assertEqual(t['start_exactly_at_5mm'], 330)
        self.assertTrue(t['tie_closed_only_by_tolerance'])
        self.assertEqual(len(t['others']), 1)


if __name__ == '__main__':
    unittest.main()
