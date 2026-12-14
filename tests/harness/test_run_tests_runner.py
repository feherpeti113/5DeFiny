"""TEST-HARDEN-01: scripts/run_tests.py failure propagation on disposable fixture trees.

Each case copies the real runner and the real child protocol byte-identically into a
temporary repository (VERSION 9.9.9) with a few tiny suites and a fixture registry, runs
``python -E -B scripts/run_tests.py --suite … --out …`` there and checks the exit code, the
per-suite status and the evidence it keeps. No real suite, engine or learning DB is touched.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / 'scripts' / 'run_tests.py'
HELPER = ROOT / 'tests' / 'child_protocol.py'
V = '9.9.9'
SRC = f'versions/v{V}/source'
SUITE_DIRS = {'pipeline': ('tests', 'test*.py', ['numpy', 'trimesh'],
                           'MIXED_ACTIVE_AND_HISTORICAL'),
              'machine': (f'{SRC}/core/machine', 'test*.py', ['numpy', 'trimesh'], 'ACTIVE'),
              'learning': (f'{SRC}/core/learning', 'test*.py', ['numpy', 'trimesh'],
                           'ACTIVE_WITH_HISTORICAL_PARTS'),
              'render': (f'{SRC}/core/ui', 'test_render_geometry.py', ['numpy'], 'ACTIVE'),
              'gui': (f'{SRC}/core/ui', 'test_[hm]*.py', ['numpy', 'PySide6'], 'ACTIVE'),
              'harness': ('tests/harness', 'test*.py', [], 'TEST_INFRASTRUCTURE')}
PLAIN = '''import os, time, unittest


class A(unittest.TestCase):
    def test_1(self):
        pass

    def test_2(self):
        {body}
'''
WRAPPED = '''import os, sys, unittest
from pathlib import Path
import child_protocol as cp
ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT / 'versions' / 'v{V}' / 'source'))
    import core  # noqa: F401


class C(unittest.TestCase):
    def test_x(self):
        {body}

    def test_y(self):
        self.assertNotIn('FIVEAXIS_MACHINE_PROFILE', os.environ)


CHILD_CASES = ('C',)


class WrapperTests(unittest.TestCase):
    def test_wrapper(self):
        cp.verify_child(self, __file__, timeout=60)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, WrapperTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), WrapperTests, CHILD_CASES)
'''


def digest(ids):
    return hashlib.sha256(''.join(f'{i}\n' for i in sorted(ids)).encode()).hexdigest()


class RunnerFixture:
    def __init__(self, base):
        self.base = Path(base)
        self.root = self.base / 'repo'
        self.write('VERSION', V + '\n')
        self.write(f'{SRC}/core/__init__.py', '')
        self.write('versions/v0.0.1/source/histmod.py', 'X = 1\n')
        (self.root / 'scripts').mkdir(parents=True)
        (self.root / 'tests').mkdir(parents=True)
        shutil.copyfile(RUNNER, self.root / 'scripts' / 'run_tests.py')
        shutil.copyfile(HELPER, self.root / 'tests' / 'child_protocol.py')
        self.ids = {name: [] for name in SUITE_DIRS}
        self.skips = {}
        self.children = {}
        self.runs = 0

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding='utf-8')

    def pipeline(self, plain_body='pass', child_body='pass'):
        self.write('tests/test_plain.py', PLAIN.format(body=plain_body))
        self.write('tests/test_wrapped.py', WRAPPED.format(V=V, body=child_body))
        self.ids['pipeline'] = ['test_plain.A.test_1', 'test_plain.A.test_2',
                                'test_wrapped.WrapperTests.test_wrapper']
        child = ['test_wrapped.C.test_x', 'test_wrapped.C.test_y']
        self.children['tests/test_wrapped.py'] = {
            'wrapper_ids': ['test_wrapped.WrapperTests.test_wrapper'], 'source_root': SRC,
            'source_policy': 'active', 'require_core': True, 'profile': {'policy': 'sanitized'},
            'extra_first_party': [], 'cwd_artifacts': [], 'baseline_sha256': digest(child),
            'ids': child}

    def registry(self, drop=None, tamper=False):
        suites = {}
        for name, (d, p, deps, ctx) in SUITE_DIRS.items():
            if name == drop:
                continue
            suites[name] = {'directory': d, 'pattern': p, 'dependencies': deps,
                            'source_context': ctx, 'expected_skips': self.skips.get(name, {}),
                            'baseline_sha256': digest(self.ids[name]),
                            'ids': list(self.ids[name])}
        if tamper:
            suites['pipeline']['ids'] = suites['pipeline']['ids'][:-1] + ['x.Y.test_z']
        self.write('scripts/test_id_registry.json', json.dumps({
            'contract': 'FIVEAXIS_TEST_ID_REGISTRY_V1', 'version': V, 'baseline': {},
            'suites': suites, 'children': self.children, 'changes': []}))

    def run(self, *args, env=None, flags=('-E', '-B')):
        self.runs += 1
        out = self.base / f'out{self.runs}'
        base_env = {k: v for k, v in os.environ.items()
                    if k not in ('FIVEAXIS_MACHINE_PROFILE', 'FIVEAXIS_CHILD_RECORD_DIR',
                                 'FIVEAXIS_CHILD_PROTOCOL_DEPTH')}
        p = subprocess.run([sys.executable, *flags, str(self.root / 'scripts' / 'run_tests.py'),
                            *args, '--out', str(out)], cwd=str(self.base),
                           env=dict(base_env, **(env or {})), capture_output=True, text=True,
                           timeout=300)
        manifest = out / 'run_manifest.json'
        data = json.loads(manifest.read_text()) if manifest.is_file() else None
        return p.returncode, data, p.stdout + p.stderr, out


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='runner-fixture-')
        self.addCleanup(self.tmp.cleanup)
        self.fx = RunnerFixture(self.tmp.name)

    def status(self, data, suite='pipeline'):
        return data['suites'][suite]['status'], ' | '.join(data['suites'][suite]['problems'])

    def test_copies_are_byte_identical(self):
        for real, copy in ((RUNNER, 'scripts/run_tests.py'), (HELPER, 'tests/child_protocol.py')):
            self.assertEqual((self.fx.root / copy).read_bytes(), real.read_bytes())

    def test_completed_suite_counts_wrappers_and_children_separately(self):
        self.fx.pipeline()
        self.fx.registry()
        code, data, out, folder = self.fx.run('--suite', 'pipeline')
        self.assertEqual(code, 0, out)
        self.assertEqual(self.status(data), ('COMPLETED', ''))
        self.assertEqual(data['suites']['pipeline']['counts'],
                         {'top_level_tests': 3, 'wrappers': 1, 'plain_tests': 2,
                          'child_tests': 2, 'unique_tests': 4, 'skipped': 0,
                          'explained_skips': [], 'loader_failures': 0})
        kept = sorted(p.name for p in (folder / 'suites/pipeline/children').iterdir())
        self.assertEqual(kept, ['test_wrapped.child.log', 'test_wrapped.record.json',
                                'test_wrapped.verdict.json'])
        for rel, digest_ in data['files'].items():
            self.assertEqual(hashlib.sha256((folder / rel).read_bytes()).hexdigest(), digest_)
        self.assertIn('suites/pipeline/execution.log', data['files'])
        self.assertIn('pipeline: COMPLETED · 3 top-level (1 wrappers, 2 plain) + 2 child = 4 '
                      'unique tests · 0 skips', out)

    def test_failing_test_fails_the_suite(self):
        self.fx.pipeline(plain_body="self.fail('boom')")
        self.fx.registry()
        code, data, out, _ = self.fx.run('--suite', 'pipeline')
        self.assertEqual(code, 1, out)
        status, problems = self.status(data)
        self.assertEqual(status, 'FAILED')
        self.assertIn("'test_plain.A.test_2': ['failure']", problems)

    def test_skip_needs_an_explanation_in_the_registry(self):
        self.fx.pipeline(plain_body="self.skipTest('later')")
        self.fx.registry()
        code, data, out, _ = self.fx.run('--suite', 'pipeline')
        self.assertEqual((code, self.status(data)[0]), (1, 'FAILED'), out)
        self.assertIn("['skip']", self.status(data)[1])
        self.fx.skips['pipeline'] = {'test_plain.A.test_2': 'fixture: explained skip'}
        self.fx.registry()
        code, data, out, _ = self.fx.run('--suite', 'pipeline')
        self.assertEqual((code, self.status(data)[0]), (0, 'COMPLETED'), out)
        self.assertEqual(data['suites']['pipeline']['counts']['skipped'], 1)

    def test_loader_failure_is_not_a_test(self):
        self.fx.pipeline()
        self.fx.write('tests/test_broken.py', 'import does_not_exist_anywhere\n')
        self.fx.registry()
        code, data, out, _ = self.fx.run('--suite', 'pipeline')
        self.assertEqual(code, 1, out)
        status, problems = self.status(data)
        self.assertEqual(status, 'FAILED')
        self.assertIn('loader failures', problems)
        self.assertNotIn('execution', data['suites']['pipeline'])     # stopped at discovery
        self.assertEqual(data['suites']['pipeline']['discovery']['load_failures'], 1)

    def test_registry_mismatch_missing_and_extra(self):
        self.fx.pipeline()
        self.fx.ids['pipeline'].append('test_plain.A.test_3')
        self.fx.registry()
        code, data, out, _ = self.fx.run('--suite', 'pipeline')
        self.assertEqual(code, 1, out)
        self.assertIn("missing 1 ['test_plain.A.test_3']", self.status(data)[1])
        self.fx.ids['pipeline'].remove('test_plain.A.test_3')
        self.fx.ids['pipeline'].remove('test_plain.A.test_1')
        self.fx.registry()
        code, data, out, _ = self.fx.run('--suite', 'pipeline')
        self.assertIn("unexpected 1 ['test_plain.A.test_1']", self.status(data)[1])

    def test_empty_suite_fails(self):
        self.fx.write('tests/harness/test_nothing.py', 'import unittest\n')
        self.fx.registry()
        code, data, out, _ = self.fx.run('--suite', 'harness')
        self.assertEqual((code, self.status(data, 'harness')[0]), (1, 'FAILED'), out)
        self.assertIn('empty suite', self.status(data, 'harness')[1])

    def test_registry_suite_set_and_integrity(self):
        self.fx.pipeline()
        self.fx.registry(drop='gui')
        code, data, out, _ = self.fx.run('--suite', 'pipeline')
        self.assertEqual(code, 1, out)
        self.assertIn('registry suites', self.status(data)[1])
        self.fx.registry(tamper=True)
        code, data, out, _ = self.fx.run('--suite', 'pipeline')
        self.assertEqual(code, 1, out)
        self.assertIn('do not replay to the frozen baseline', self.status(data)[1])

    def test_missing_dependency_blocks(self):
        self.fx.pipeline()
        self.fx.registry()
        code, data, out, _ = self.fx.run('--suite', 'pipeline', flags=('-S', '-E', '-B'))
        self.assertEqual(code, 2, out)
        self.assertEqual(self.status(data)[0], 'BLOCKED')
        self.assertIn('missing modules: numpy, trimesh', self.status(data)[1])

    def test_profile_default_clears_the_ambient_variable_and_explicit_is_logged(self):
        self.fx.pipeline(plain_body="self.assertEqual(os.environ.get("
                                    "'FIVEAXIS_MACHINE_PROFILE'), os.environ['EXPECT'] or None)")
        self.fx.registry()
        code, data, out, _ = self.fx.run('--suite', 'pipeline', env={
            'FIVEAXIS_MACHINE_PROFILE': 'legacy', 'EXPECT': ''})
        self.assertEqual(code, 0, out)
        self.assertEqual(data['machine_profile']['mode'], 'default')
        self.assertIsNone(data['suites']['pipeline']['profile_env_at_start'])
        self.assertIn('FIVEAXIS_MACHINE_PROFILE', data['environment']['removed'])
        code, data, out, _ = self.fx.run('--suite', 'pipeline', '--machine-profile', 'legacy',
                                         env={'EXPECT': 'legacy'})
        self.assertEqual(code, 0, out)        # the wrapper child still sees no profile
        self.assertEqual(data['machine_profile'], {'mode': 'explicit', 'value': 'legacy'})
        self.assertEqual(data['suites']['pipeline']['profile_env_at_start'], 'legacy')
        self.assertIn('machine profile: explicit legacy', out)

    def test_failing_child_fails_its_wrapper_and_the_suite(self):
        self.fx.pipeline(child_body="self.fail('child boom')")
        self.fx.registry()
        code, data, out, folder = self.fx.run('--suite', 'pipeline')
        self.assertEqual(code, 1, out)
        problems = self.status(data)[1]
        self.assertIn("'test_wrapped.WrapperTests.test_wrapper': ['failure']", problems)
        self.assertIn('expected one passing child verdict', problems)
        verdict = json.loads((folder / 'suites/pipeline/children/test_wrapped.verdict.json')
                             .read_text())
        self.assertFalse(verdict['ok'])

    def test_discover_only_is_not_a_result(self):
        self.fx.pipeline()
        self.fx.registry()
        code, data, out, folder = self.fx.run('--suite', 'pipeline', '--discover-only')
        self.assertEqual(code, 0, out)
        self.assertEqual(self.status(data)[0], 'DISCOVERED')
        self.assertFalse((folder / 'suites/pipeline/execution.json').exists())
        self.assertIn('nothing ran', out)

    def test_suite_timeout_fails(self):
        self.fx.pipeline(plain_body='time.sleep(60)')
        self.fx.registry()
        code, data, out, _ = self.fx.run('--suite', 'pipeline', '--suite-timeout', '5')
        self.assertEqual(code, 1, out)
        self.assertIn('timed out after 5.0 s', self.status(data)[1])

    def test_active_suite_loading_another_source_root_fails(self):
        self.fx.write(f'{SRC}/core/machine/test_m.py', (
            'import sys, unittest\nfrom pathlib import Path\n'
            "sys.path.append(str(Path(__file__).resolve().parents[4] / 'v0.0.1' / 'source'))\n"
            'import histmod  # noqa: E402,F401\n\n\nclass M(unittest.TestCase):\n'
            '    def test_m(self):\n        pass\n'))
        self.fx.ids['machine'] = ['test_m.M.test_m']
        self.fx.registry()
        code, data, out, _ = self.fx.run('--suite', 'machine')
        self.assertEqual(code, 1, out)
        self.assertIn("labelled ACTIVE but loaded ['versions/v0.0.1/source']",
                      self.status(data, 'machine')[1])

    def test_out_folder_must_be_new_or_empty(self):
        self.fx.registry()
        out = self.fx.base / 'used'
        out.mkdir()
        (out / 'x').write_text('x')
        p = subprocess.run([sys.executable, '-E', '-B', str(self.fx.root / 'scripts/run_tests.py'),
                            '--suite', 'harness', '--out', str(out)], capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(p.returncode, 1)
        self.assertIn('--out must be new or empty', p.stderr)

    # --- TEST-MIGRATE-01: targeted runs with --select
    def test_select_runs_only_the_selected_file_against_its_registry_part(self):
        self.fx.pipeline()
        self.fx.registry()
        code, data, out, folder = self.fx.run('--select', 'tests/test_wrapped.py')
        self.assertEqual(code, 0, out)
        self.assertEqual(self.status(data), ('SUBSET_COMPLETED', ''))
        self.assertEqual(list(data['suites']), ['pipeline'])
        c = data['suites']['pipeline']['counts']
        self.assertEqual((c['top_level_tests'], c['wrappers'], c['child_tests'],
                          c['unique_tests']), (1, 1, 2, 2))
        executed = json.loads((folder / 'suites/pipeline/execution.json').read_text())
        self.assertEqual([r['id'] for r in executed['results']],
                         ['test_wrapped.WrapperTests.test_wrapper'])
        self.assertIn('selected 1 file(s), not a suite result', out)

    def test_select_detects_a_missing_registry_id_of_the_selected_file(self):
        self.fx.pipeline()
        self.fx.ids['pipeline'].append('test_wrapped.WrapperTests.test_gone')
        self.fx.registry()
        code, data, out, _ = self.fx.run('--select', 'tests/test_wrapped.py')
        self.assertEqual(code, 1, out)
        self.assertIn("missing 1 ['test_wrapped.WrapperTests.test_gone']",
                      self.status(data)[1])

    def test_select_rejects_a_file_outside_the_suites(self):
        self.fx.pipeline()
        self.fx.registry()
        self.fx.write('tests/fixtures/test_elsewhere.py', 'import unittest\n')
        for rel in ('tests/fixtures/test_elsewhere.py', 'tests/test_missing.py'):
            code, data, out, _ = self.fx.run('--select', rel)
            self.assertEqual((code, data), (1, None), out)
            self.assertIn(f'--select {rel}: not a test file of exactly one selected suite', out)


if __name__ == '__main__':
    unittest.main()
