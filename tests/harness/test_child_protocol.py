"""TEST-HARDEN-01: tests/child_protocol.py on disposable fixture trees.

Each case writes a small repository (VERSION 9.9.9, an active source root, a historical
v0.0.1 root, a root ``core`` imitating the shim, a byte-identical copy of the helper in
tests/, a fixture registry) and one wrapper file whose child behaves as the case requires.
The parent side is the real helper (loaded by path, no sys.path change) with ``root`` set
to the fixture; the child imports the fixture's copy. Real children are used wherever the
behaviour can really happen; crafted ("fake") children write a record directly to exercise
the parent's schema checks. The 21 CHECKPOINT-04-FIX-R2 controls are reproduced by name
(F1_CONTROLS) next to the new ones; the FIX-R2 evidence itself is not rerun or rewritten.
"""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / 'tests' / 'child_protocol.py'
_spec = importlib.util.spec_from_file_location('fiveaxis_child_protocol_under_test', HELPER)
cp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cp)

V = '9.9.9'
ACTIVE = f'versions/v{V}/source'
HIST = 'versions/v0.0.1/source'
STEM = 'test_fx'
HEADER = '''\
import os, sys, time, unittest
from pathlib import Path
{pre_import}
import child_protocol as cp
ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / ('v' + (ROOT / 'VERSION').read_text().strip()) / 'source'
HIST = ROOT / 'versions' / 'v0.0.1' / 'source'
if __name__ == '__main__':
{guard}
'''
FOOTER = '''
CHILD_CASES = {cases!r}


class WrapperTests(unittest.TestCase):
    def test_wrapper(self):
        cp.verify_child(self, __file__, timeout=60, root=ROOT)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, WrapperTests, CHILD_CASES)


if __name__ == '__main__':
{main}
'''
ACTIVE_GUARD = '    sys.path.insert(0, str(SOURCE))\n    import core  # noqa: F401\n'
FLAT = ('import unittest\n'
        'def flat(s):\n'
        '    for t in s:\n'
        '        yield from (flat(t) if isinstance(t, unittest.TestSuite) else [t])\n')
PASSING = '''
class A(unittest.TestCase):
    def test_one(self):
        self.assertTrue(True)
'''
# the FIX-R2 F1 controls (negative_controls.json) → the test reproducing each one here
F1_CONTROLS = {
    'positive_active_source': 'test_positive_one_test',
    'empty_child': 'test_empty_child_suite',
    'wrong_source_v2_0_11': 'test_wrong_source_root',
    'root_core_shim': 'test_root_core_shim',
    'no_core_imported': 'test_no_core_imported',
    'skipped_test': 'test_outcomes_other_than_success',
    'failing_test': 'test_outcomes_other_than_success',
    'erroring_test': 'test_outcomes_other_than_success',
    'subtest_failure': 'test_outcomes_other_than_success',
    'expected_failure': 'test_outcomes_other_than_success',
    'unexpected_success': 'test_outcomes_other_than_success',
    'wrong_test_ids': 'test_missing_id_replaced_at_identical_count',
    'extra_test': 'test_extra_test',
    'nonzero_exit_valid_record': 'test_nonzero_exit_with_valid_record',
    'missing_record': 'test_missing_record',
    'malformed_record': 'test_malformed_record_json',
    'foreign_record_contract': 'test_wrong_record_schema',
    'import_error_before_run': 'test_import_error_before_run',
    'timeout': 'test_timeout',
    'profile_variable_leak': 'test_profile_variable_leak',
    'writes_into_cwd': 'test_writes_into_cwd',
}


class Fixture:
    def __init__(self, base):
        self.root = Path(base) / 'repo'
        for rel, text in {
                'VERSION': V + '\n',
                f'{ACTIVE}/core/__init__.py': 'MARK = "active"\n',
                f'{ACTIVE}/core/mixed.py': ('import sys\nfrom pathlib import Path\n'
                                            'sys.path.append(str(Path(__file__).resolve()'
                                            '.parents[3] / "v0.0.1" / "source"))\n'
                                            'import histmod  # noqa: F401,E402\n'),
                f'{HIST}/core/__init__.py': 'MARK = "historical"\n',
                f'{HIST}/histmod.py': 'X = 1\n',
                'core/__init__.py': 'MARK = "root shim"\n'}.items():
            self.write(rel, text)
        (self.root / 'tests').mkdir()
        shutil.copyfile(HELPER, self.root / 'tests' / 'child_protocol.py')
        self.script = self.root / 'tests' / f'{STEM}.py'
        self.entry = {'wrapper_ids': [f'{STEM}.WrapperTests.test_wrapper'],
                      'source_root': ACTIVE, 'source_policy': 'active', 'require_core': True,
                      'profile': {'policy': 'sanitized'}, 'extra_first_party': [],
                      'cwd_artifacts': [], 'ids': [f'{STEM}.A.test_one']}

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding='utf-8')

    def wrapper(self, body=PASSING, cases=('A',), guard=ACTIVE_GUARD, pre_import='',
                main='    cp.main(globals(), WrapperTests, CHILD_CASES)\n'):
        self.write(f'tests/{STEM}.py', HEADER.format(pre_import=pre_import, guard=guard)
                   + body + FOOTER.format(cases=tuple(cases), main=main))

    def fake(self, record=None, exit_code=0, raw=None):
        """A crafted child: writes ``record`` (or raw text) and exits with ``exit_code``."""
        payload = repr(raw) if raw is not None else repr(json.dumps(record))
        self.write(f'tests/{STEM}.py', textwrap.dedent(f'''\
            import sys
            if '--child-record' in sys.argv and {payload} != repr(None):
                open(sys.argv[sys.argv.index('--child-record') + 1], 'w').write({payload})
            sys.exit({exit_code})
            '''))

    def registry(self, **changes):
        entry = dict(self.entry, **changes)
        entry['baseline_sha256'] = cp.ids_digest(entry['ids'])
        reg = {'contract': cp.REGISTRY_CONTRACT, 'version': V, 'baseline': {},
               'suites': {}, 'children': {f'tests/{STEM}.py': entry}, 'changes': []}
        self.write('scripts/test_id_registry.json', json.dumps(reg))
        return reg

    def verify(self, test=None, timeout=60):
        return cp.verify_child(test, self.script, timeout=timeout, root=self.root)

    def valid_record(self, **over):
        rec = {'contract': cp.RECORD_CONTRACT, 'script': f'tests/{STEM}.py',
               'module_stem': STEM, 'child_cases': ['A'], 'tests_run': 1,
               'results': [{'id': f'{STEM}.A.test_one', 'outcomes': ['success'],
                            'subtests_passed': 0, 'seconds': 0.01}],
               'diagnostics': [],
               'first_party_modules': {'__main__': f'tests/{STEM}.py',
                                       'core': f'{ACTIVE}/core/__init__.py',
                                       'child_protocol': 'tests/child_protocol.py'},
               'core_file': f'{ACTIVE}/core/__init__.py', 'sys_path_head': [],
               'profile': {'env_at_import': None, 'env_at_start': None, 'env_at_end': None,
                           'default_profile': None},
               'python': {'executable': sys.executable, 'version': '3',
                          'ignore_environment': 1, 'dont_write_bytecode': 1},
               'cwd': '/tmp/x', 'runtime': {'started_utc': 'x', 'seconds': 0.1},
               'was_successful': True}
        rec.update(over)
        return rec


class _Wrapper:
    def __init__(self, tid):
        self.tid = tid

    def id(self):
        return self.tid


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='child-protocol-')
        self.addCleanup(self.tmp.cleanup)
        self.fx = Fixture(self.tmp.name)
        env = {k: v for k, v in os.environ.items()
               if k not in (cp.RECORD_DIR_ENV, cp.DEPTH_ENV, cp.PROFILE_ENV)}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def rejected(self, *needles, test=None, timeout=60):
        with self.assertRaises(cp.ChildProtocolError) as ctx:
            self.fx.verify(test=test, timeout=timeout)
        text = str(ctx.exception)
        for needle in needles:
            self.assertIn(needle, text)
        return text

    def test_helper_copy_is_byte_identical(self):
        self.assertEqual(hashlib.sha256((self.fx.root / 'tests' / 'child_protocol.py')
                                        .read_bytes()).hexdigest(),
                         hashlib.sha256(HELPER.read_bytes()).hexdigest())

    # ---- accepted
    def test_positive_one_test(self):
        self.fx.wrapper()
        self.fx.registry()
        verdict = self.fx.verify(test=_Wrapper(f'{STEM}.WrapperTests.test_wrapper'))
        self.assertTrue(verdict['ok'])
        self.assertEqual((verdict['tests_run'], verdict['exit'], verdict['cwd_entries']),
                         (1, 0, []))
        self.assertIn(cp.DEPTH_ENV, verdict['env_set'])

    def test_positive_multiple_tests_and_classes(self):
        body = PASSING + '''
class B(unittest.TestCase):
    def test_two(self):
        pass

    def test_three(self):
        with self.subTest(k=1):
            pass
'''
        self.fx.wrapper(body=body, cases=('A', 'B'))
        self.fx.registry(ids=[f'{STEM}.A.test_one', f'{STEM}.B.test_three',
                              f'{STEM}.B.test_two'])
        self.assertEqual(self.fx.verify()['tests_run'], 3)

    def test_explicit_legacy_profile(self):
        body = '''
class A(unittest.TestCase):
    def test_one(self):
        self.assertEqual(os.environ.get('FIVEAXIS_MACHINE_PROFILE'), 'legacy')
'''
        self.fx.wrapper(body=body)
        self.fx.registry(profile={'policy': 'explicit', 'value': 'legacy'})
        with mock.patch.dict(os.environ, {cp.PROFILE_ENV: 'config-v1.2'}):
            verdict = self.fx.verify()
        self.assertIn(cp.PROFILE_ENV, verdict['env_set'])
        self.assertIn(cp.PROFILE_ENV, verdict['env_removed'])

    def test_ambient_profile_is_sanitised(self):
        body = '''
class A(unittest.TestCase):
    def test_one(self):
        self.assertNotIn('FIVEAXIS_MACHINE_PROFILE', os.environ)
        self.assertNotIn('PYTHONHASHSEED', os.environ)
'''
        self.fx.wrapper(body=body)
        self.fx.registry()
        with mock.patch.dict(os.environ, {cp.PROFILE_ENV: 'legacy', 'PYTHONHASHSEED': '1'}):
            verdict = self.fx.verify()
        self.assertEqual(sorted(set(verdict['env_removed'])
                                & {cp.PROFILE_ENV, 'PYTHONHASHSEED'}),
                         [cp.PROFILE_ENV, 'PYTHONHASHSEED'])

    def test_explicit_historical_root(self):
        self.fx.wrapper(guard='    sys.path.insert(0, str(HIST))\n    import core\n')
        self.fx.registry(source_root=HIST, source_policy='historical')
        self.assertTrue(self.fx.verify()['ok'])

    def test_allowlisted_cwd_artifact_and_record_outside_cwd(self):
        body = '''
class A(unittest.TestCase):
    def test_one(self):
        Path('allowed.tmp').write_text('x')
        Path(os.environ['TMPDIR'], 'scratch.tmp').write_text('y')
'''
        self.fx.wrapper(body=body)
        self.fx.registry(cwd_artifacts=['allowed.tmp'])
        verdict = self.fx.verify()
        self.assertEqual(verdict['cwd_entries'], ['allowed.tmp'])
        self.assertTrue(verdict['record_present'])

    def test_records_are_kept_when_requested(self):
        self.fx.wrapper()
        self.fx.registry()
        keep = Path(self.tmp.name) / 'kept'
        with mock.patch.dict(os.environ, {cp.RECORD_DIR_ENV: str(keep)}):
            self.fx.verify()
            self.fx.verify()
        self.assertEqual(sorted(p.name for p in keep.iterdir()),
                         [f'{STEM}.2.child.log', f'{STEM}.2.record.json',
                          f'{STEM}.2.verdict.json', f'{STEM}.child.log', f'{STEM}.record.json',
                          f'{STEM}.verdict.json'])
        record = json.loads((keep / f'{STEM}.record.json').read_text())
        self.assertEqual(record['contract'], cp.RECORD_CONTRACT)

    def test_direct_script_interface_runs_the_child_suite(self):
        self.fx.wrapper()
        p = subprocess.run([sys.executable, '-E', '-B', str(self.fx.script), '-v'],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('test_one (__main__.A) ... ok', p.stderr)
        self.assertIn('Ran 1 test', p.stderr)

    def test_discovery_parent_imports_nothing_of_core(self):
        self.fx.wrapper()
        self.fx.registry()
        code = FLAT + ('import sys; s = unittest.TestLoader().discover("tests", "test_fx.py");'
                       'print([t.id() for t in flat(s)], "core" in sys.modules)')
        p = subprocess.run([sys.executable, '-E', '-B', '-c', code], cwd=self.fx.root,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.stdout.strip(), f"['{STEM}.WrapperTests.test_wrapper'] False",
                         p.stderr)

    # ---- rejected: outcomes, IDs, suites
    def test_outcomes_other_than_success(self):
        cases = {
            'failure': "self.fail('boom')",
            'error': "raise RuntimeError('boom')",
            'skip': "self.skipTest('not here')",
            'subtest_failure': "\n        with self.subTest(k=1):\n            self.fail('sub')",
        }
        for outcome, stmt in cases.items():
            with self.subTest(outcome=outcome):
                self.fx.wrapper(body=f'''
class A(unittest.TestCase):
    def test_one(self):
        {stmt}
''')
                self.fx.registry()
                text = self.rejected(f"not passed: {{'{STEM}.A.test_one': ['{outcome}']}}")
                # unittest exits 0 on a skip: the record, not the exit code, rejects it
                self.assertEqual('child exit code 1' in text, outcome != 'skip', text)
        for outcome, deco, stmt in (('expected_failure', '@unittest.expectedFailure',
                                     "self.fail('x')"),
                                    ('unexpected_success', '@unittest.expectedFailure',
                                     'pass')):
            with self.subTest(outcome=outcome):
                self.fx.wrapper(body=f'''
class A(unittest.TestCase):
    {deco}
    def test_one(self):
        {stmt}
''')
                self.fx.registry()
                text = self.rejected(f"['{outcome}']")
                if outcome == 'expected_failure':
                    self.assertNotIn('child exit code', text)   # unittest calls it success

    def test_empty_child_suite(self):
        self.fx.wrapper(body='\nclass A(unittest.TestCase):\n    pass\n')
        self.fx.registry()
        self.rejected('empty child suite', 'missing')

    def test_missing_id_replaced_at_identical_count(self):
        body = '''
class A(unittest.TestCase):
    def test_one(self):
        pass

    def test_replacement(self):
        pass
'''
        self.fx.wrapper(body=body)
        self.fx.registry(ids=[f'{STEM}.A.test_one', f'{STEM}.A.test_two'])
        self.rejected(f"missing ['{STEM}.A.test_two']", f"unexpected ['{STEM}.A.test_replacement']",
                      'ran 2, expected 2')

    def test_extra_test(self):
        self.fx.wrapper(body=PASSING + '\n    def test_extra(self):\n        pass\n')
        self.fx.registry()
        self.rejected(f"unexpected ['{STEM}.A.test_extra']")

    def test_duplicate_ids(self):
        self.fx.fake(self.fx.valid_record(
            tests_run=2, results=[{'id': f'{STEM}.A.test_one', 'outcomes': ['success'],
                                   'subtests_passed': 0, 'seconds': 0.0}] * 2))
        self.fx.registry()
        self.rejected(f"duplicated ['{STEM}.A.test_one']")

    def test_class_fixture_error_outside_tests(self):
        body = PASSING + '''
    @classmethod
    def setUpClass(cls):
        raise RuntimeError('class fixture')
'''
        self.fx.wrapper(body=body)
        self.fx.registry()
        self.rejected('tests_run 0 != 1 result entries', 'setUpClass')

    def test_stray_testcase_class_fails_discovery(self):
        self.fx.wrapper(body=PASSING + '\n\nclass Forgotten(unittest.TestCase):\n'
                                       '    def test_x(self):\n        pass\n')
        self.fx.registry()
        code = FLAT + 's = unittest.TestLoader().discover("tests", "test_fx.py"); ' \
                      'print([t.id() for t in flat(s)])'
        p = subprocess.run([sys.executable, '-E', '-B', '-c', code], cwd=self.fx.root,
                           capture_output=True, text=True, timeout=60)
        self.assertIn('_FailedTest', p.stdout, p.stderr)
        self.rejected("neither child cases nor the wrapper", "['Forgotten']")

    # ---- rejected: source roots and imports
    def test_wrong_source_root(self):
        self.fx.wrapper(guard='    sys.path.insert(0, str(HIST))\n    import core\n')
        self.fx.registry()
        self.rejected(f'core package loaded from {HIST}/core/__init__.py',
                      'first-party modules outside')

    def test_mixed_transitive_module(self):
        self.fx.wrapper(guard=ACTIVE_GUARD + '    import core.mixed  # noqa: F401\n')
        self.fx.registry()
        self.rejected(f"'histmod': '{HIST}/histmod.py'")

    def test_root_core_shim(self):
        self.fx.wrapper(guard='    sys.path.insert(0, str(ROOT))\n    import core\n')
        self.fx.registry()
        self.rejected('core package loaded from core/__init__.py')

    def test_no_core_imported(self):
        self.fx.wrapper(guard='    pass\n')
        self.fx.registry()
        self.rejected('core package loaded from None')

    def test_import_error_before_run(self):
        self.fx.wrapper(guard='    import does_not_exist_anywhere  # noqa: F401\n')
        self.fx.registry()
        self.rejected('child exit code 1', 'child record missing', 'ModuleNotFoundError')

    def test_registry_source_root_must_follow_version(self):
        self.fx.wrapper()
        self.fx.registry(source_root=HIST)          # declared active but not the VERSION root
        self.rejected('is not the VERSION root')

    # ---- rejected: process and record
    def test_profile_variable_leak(self):
        self.fx.wrapper(pre_import="os.environ['FIVEAXIS_MACHINE_PROFILE'] = 'legacy'")
        self.fx.registry()
        self.rejected('the ambient profile variable reached the child')
        self.fx.fake(self.fx.valid_record(profile={'env_at_import': None,
                                                   'env_at_start': 'legacy',
                                                   'env_at_end': 'legacy',
                                                   'default_profile': None}))
        self.rejected('the ambient profile variable reached the child')

    def test_explicit_profile_not_in_force(self):
        self.fx.fake(self.fx.valid_record())
        self.fx.registry(profile={'policy': 'explicit', 'value': 'legacy'})
        self.rejected("explicit profile 'legacy' not in force")

    def test_timeout(self):
        self.fx.wrapper(body='''
class A(unittest.TestCase):
    def test_one(self):
        time.sleep(30)
''')
        self.fx.registry()
        self.rejected('child timed out after 2 s', 'child record missing', timeout=2)

    def test_missing_record(self):
        self.fx.fake(None, exit_code=0)
        self.fx.registry()
        text = self.rejected('child record missing')
        self.assertNotIn('child exit code', text)

    def test_nonzero_exit_with_valid_record(self):
        self.fx.wrapper(main='    code = cp.run_child(globals(), WrapperTests, CHILD_CASES, '
                             'sys.argv[sys.argv.index("--child-record") + 1])\n'
                             '    sys.exit(3)\n')
        self.fx.registry()
        text = self.rejected('child exit code 3')
        self.assertNotIn('not passed', text)

    def test_malformed_record_json(self):
        self.fx.fake(raw='{"contract": ')
        self.fx.registry()
        self.rejected('child record malformed')
        self.fx.fake(raw='{"contract": 1, "contract": 2}')
        self.rejected('duplicate JSON key')

    def test_wrong_record_schema(self):
        self.fx.fake({'contract': 'ACTIVE_CHILD_RECORD_V1', 'tests_run': 1})
        self.fx.registry()
        self.rejected('unexpected child record contract ACTIVE_CHILD_RECORD_V1')
        self.fx.fake(dict(self.fx.valid_record(), extra_field=1))
        self.rejected("['extra_field'] missing or unexpected")

    def test_malformed_types(self):
        self.fx.registry()
        for over, field in (({'tests_run': '1'}, 'tests_run'), ({'tests_run': True}, 'tests_run'),
                            ({'results': [{'id': 1, 'outcomes': ['success'],
                                           'subtests_passed': 0, 'seconds': 0}]}, 'results[]'),
                            ({'results': [{'id': f'{STEM}.A.test_one', 'outcomes': ['passed'],
                                           'subtests_passed': 0, 'seconds': 0}]}, 'results[]'),
                            ({'python': {'executable': 'x', 'version': '3',
                                         'ignore_environment': '1',
                                         'dont_write_bytecode': 1}}, 'python'),
                            ({'first_party_modules': {'core': 1}}, 'first_party_modules'),
                            ({'was_successful': 'yes'}, 'was_successful')):
            with self.subTest(field=field, over=over):
                self.fx.fake(self.fx.valid_record(**over))
                self.rejected('malformed child record fields', field)

    def test_without_isolation_flags(self):
        self.fx.fake(self.fx.valid_record(python={'executable': 'x', 'version': '3',
                                                  'ignore_environment': 0,
                                                  'dont_write_bytecode': 0}))
        self.fx.registry()
        self.rejected('child did not run with -E -B')

    def test_crafted_valid_record_is_accepted(self):
        self.fx.fake(self.fx.valid_record())
        self.fx.registry()
        self.assertTrue(self.fx.verify()['ok'])       # the schema checks are not vacuous

    def test_writes_into_cwd(self):
        self.fx.wrapper(body='''
class A(unittest.TestCase):
    def test_one(self):
        Path('stray.txt').write_text('x')
''')
        self.fx.registry()
        self.rejected("child wrote into its working directory: ['stray.txt']")

    def test_unregistered_wrapper_and_file(self):
        self.fx.wrapper()
        self.fx.registry()
        self.rejected('is not registered', test=_Wrapper('other.Wrapper.test_x'))
        self.fx.registry(wrapper_ids=[])
        reg = json.loads((self.fx.root / 'scripts/test_id_registry.json').read_text())
        reg['children'] = {}
        self.fx.write('scripts/test_id_registry.json', json.dumps(reg))
        self.rejected('no registry entry for tests/test_fx.py')

    def test_recursion_guard(self):
        self.fx.wrapper()
        self.fx.registry()
        with mock.patch.dict(os.environ, {cp.DEPTH_ENV: '1'}):
            self.rejected('recursive wrapper')


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='child-registry-')
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'registry.json'
        self.base = ['m.A.test_a', 'm.A.test_b']
        self.reg = {'contract': cp.REGISTRY_CONTRACT, 'version': V, 'baseline': {},
                    'suites': {'s': {'ids': list(self.base),
                                     'baseline_sha256': cp.ids_digest(self.base)}},
                    'children': {}, 'changes': []}

    def load(self):
        self.path.write_text(json.dumps(self.reg))
        return cp.load_registry(self.path)

    def test_frozen_baseline_loads(self):
        self.assertEqual(self.load()['suites']['s']['ids'], self.base)

    def test_unreviewed_edit_is_rejected(self):
        self.reg['suites']['s']['ids'] = ['m.A.test_a', 'm.A.test_c']
        with self.assertRaisesRegex(cp.ChildProtocolError, 'do not replay'):
            self.load()

    def test_reviewed_rename_and_addition_keep_the_old_ids(self):
        self.reg['suites']['s']['ids'] = ['m.A.test_a', 'm.A.test_c', 'm.B.test_new']
        self.reg['changes'] = [
            {'task': 'T', 'scope': 'suite:s', 'kind': 'rename', 'map': [['m.A.test_b',
                                                                         'm.A.test_c']],
             'reason': 'renamed', 'reviewed': 'user'},
            {'task': 'T', 'scope': 'suite:s', 'kind': 'add', 'ids': ['m.B.test_new'],
             'reason': 'new', 'reviewed': 'user'}]
        self.load()
        self.assertEqual(sorted(cp.replay_baseline(self.reg['suites']['s']['ids'],
                                                   self.reg['changes'])), self.base)

    def test_change_without_review_or_mapping_is_rejected(self):
        self.reg['suites']['s']['ids'] = ['m.A.test_a', 'm.A.test_c']
        for change in ({'task': 'T', 'scope': 'suite:s', 'kind': 'rename',
                        'map': [['m.A.test_b', 'm.A.test_c']], 'reason': 'r'},
                       {'task': 'T', 'scope': 'suite:s', 'kind': 'rename',
                        'ids': ['m.A.test_c'], 'reason': 'r', 'reviewed': 'u'},
                       {'task': 'T', 'scope': 'suite:x', 'kind': 'add',
                        'ids': ['m.A.test_c'], 'reason': 'r', 'reviewed': 'u'}):
            with self.subTest(change=change):
                self.reg['changes'] = [change]
                with self.assertRaises(cp.ChildProtocolError):
                    self.load()

    def test_duplicate_keys_and_wrong_contract_are_rejected(self):
        self.path.write_text('{"contract": "x", "contract": "y"}')
        with self.assertRaisesRegex(cp.ChildProtocolError, 'duplicate JSON key'):
            cp.load_registry(self.path)
        self.reg['contract'] = 'OTHER'
        with self.assertRaisesRegex(cp.ChildProtocolError, 'contract'):
            self.load()

    def test_f1_control_map_is_complete(self):
        f1 = ROOT / 'headless_results' / 'checkpoint_04_fix_r2' / 'negative_controls.json'
        self.assertTrue(f1.is_file(), f'FIX-R2 evidence missing: {f1} (not a pass)')
        names = set(next(iter(json.loads(f1.read_text())['targets'].values())))
        self.assertEqual(names, set(F1_CONTROLS))
        self.assertTrue(set(F1_CONTROLS.values()) <= set(dir(ProtocolTests)))


if __name__ == '__main__':
    unittest.main()
