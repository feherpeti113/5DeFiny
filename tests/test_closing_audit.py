"""TASK-02.7.6A.1 closing audit: the proof source closure is complete."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    'task_02_07_06a_1_closing_audit', ROOT / 'scripts' / 'task_02_07_06a_1_closing_audit.py')
ca = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ca)


class ClosureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clo = ca.runtime_closure()

    def test_proof_modules_and_profile_are_in_the_closure(self):
        mods = set(self.clo['modules'])
        for rel in ('versions/v2.0.11/source/core/machine/motion_bound.py',
                    'versions/v2.0.11/source/core/machine/motion_transition.py',
                    'versions/v2.0.11/source/core/machine/radial_geometry.py',
                    'versions/v2.0.11/source/core/machine/kinematics.py',
                    'versions/v2.0.11/source/core/machine/boundary_search.py',
                    'versions/v2.0.11/source/core/machine/head_position_search.py',
                    'scripts/task_02_07_06a_1_requalify.py',
                    'scripts/task_02_07_06a_transitions.py',
                    'scripts/log_code_01.py'):
            self.assertIn(rel, mods)
        self.assertIn('versions/v2.0.11/config/fiveaxis_machine_geometry_v1_2.json',
                      self.clo['data'])
        self.assertEqual(self.clo['check']['status'], 'NO_DETECTED_VIOLATION')

    def test_every_closure_file_exists(self):
        for rel in self.clo['modules'] + self.clo['data'] + ca.TESTS_IN_PACKAGE:
            self.assertTrue((ROOT / rel).is_file(), rel)


if __name__ == '__main__':
    unittest.main()
