"""Common child protocol of the FiveAxis self-relaunch test wrappers (TEST-HARDEN-01).

Test infrastructure only: standard library, never imports production code, so a wrapper
file loaded by discovery (``python -m unittest discover``) imports nothing of ``core``.

A wrapper file keeps its test classes and declares

    CHILD_CASES = ('SomeTest', 'OtherTest')            # what the child interpreter runs

    class ActiveSomethingTests(unittest.TestCase):     # the only test discovery sees
        def test_active_something(self):
            cp.verify_child(self, __file__, timeout=600)

    def load_tests(loader, _tests, _pattern):
        return cp.load_tests(globals(), loader, ActiveSomethingTests, CHILD_CASES)

    if __name__ == '__main__':
        cp.main(globals(), ActiveSomethingTests, CHILD_CASES)

Parent (``verify_child``): runs ``sys.executable -E -B <absolute script> --child-record
<path>`` in an empty temporary working directory with a controlled environment (PYTHON*,
the ambient FIVEAXIS_MACHINE_PROFILE and this protocol's own variables removed; TMPDIR
isolated; the profile set only when the registry entry declares an explicit profile), and
fails closed unless the child record proves: exit 0; contract and field types valid; the
exact expected test-ID multiset of the frozen registry (scripts/test_id_registry.json), each
test exactly one ``success``; no skip, failure, error, expected failure, unexpected success,
subtest failure; a non-empty suite; ``-E`` and ``-B`` in force; ``core`` from the registry's
source root and every first-party module (transitive imports included) from that root or an
explicitly listed file; the declared profile context; no file written into the working
directory except the registry's explicit artifact allowlist; no timeout.

Child (``main``/``run_child``): runs CHILD_CASES in this interpreter and writes the record.
Direct use ``python tests/test_x.py [unittest options]`` runs the child suite in-process.

The registry is a frozen, reviewed baseline: actual discovery is compared with it, never the
reverse. Additions, removals and renames are explicit ``changes`` entries; replaying them
backwards must reproduce the baseline digest, so old IDs stay mapped and preserved.
"""

import collections
import functools
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

RECORD_CONTRACT = 'FIVEAXIS_CHILD_RECORD_V1'
VERDICT_CONTRACT = 'FIVEAXIS_CHILD_VERDICT_V1'
REGISTRY_CONTRACT = 'FIVEAXIS_TEST_ID_REGISTRY_V1'
ROOT = Path(__file__).resolve().parents[1]
REGISTRY_NAME = Path('scripts') / 'test_id_registry.json'
PROFILE_ENV = 'FIVEAXIS_MACHINE_PROFILE'
RECORD_DIR_ENV = 'FIVEAXIS_CHILD_RECORD_DIR'      # parent only: keep records/logs/verdicts
DEPTH_ENV = 'FIVEAXIS_CHILD_PROTOCOL_DEPTH'       # set in every child: recursion guard
SANITIZED, EXPLICIT = 'sanitized', 'explicit'
ACTIVE, HISTORICAL = 'active', 'historical'
OUTCOMES = ('success', 'failure', 'error', 'skip', 'expected_failure', 'unexpected_success',
            'subtest_failure', 'subtest_error')
OUTPUT_TAIL = 8000
_PROFILE_AT_IMPORT = os.environ.get(PROFILE_ENV)


class ChildProtocolError(AssertionError):
    """A wrapper's child did not prove what the registry expects (fail closed)."""


# ------------------------------------------------------------------ registry
def ids_digest(ids):
    """Order-free digest of an ID multiset (duplicates count)."""
    return hashlib.sha256(''.join(f'{i}\n' for i in sorted(ids)).encode('utf-8')).hexdigest()


def _strict_json(text, what):
    def pairs(items):
        keys = [k for k, _ in items]
        if len(keys) != len(set(keys)):
            raise ChildProtocolError(f'{what}: duplicate JSON key')
        return dict(items)

    def constant(name):
        raise ChildProtocolError(f'{what}: non-finite number {name}')
    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
    except ValueError as exc:
        raise ChildProtocolError(f'{what}: malformed JSON ({exc})') from None


def _str_list(value):
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def replay_baseline(ids, changes):
    """Undo ``changes`` (latest first) on ``ids``; returns the baseline ID list."""
    current = list(ids)
    for change in reversed(changes):
        kind = change['kind']
        if kind == 'add':
            for i in change['ids']:
                if i not in current:
                    raise ChildProtocolError(f'registry change adds {i!r}, not present now')
                current.remove(i)
        elif kind == 'remove':
            current.extend(change['ids'])
        elif kind == 'rename':
            for old, new in change['map']:
                if new not in current:
                    raise ChildProtocolError(f'registry rename target {new!r} not present')
                current[current.index(new)] = old
    return current


def load_registry(path):
    """Load and validate the frozen registry; every scope must replay to its baseline."""
    path = Path(path)
    try:
        text = path.read_text(encoding='utf-8')
    except OSError as exc:
        raise ChildProtocolError(f'test ID registry unreadable: {path} ({exc})') from None
    reg = _strict_json(text, 'registry')
    if not isinstance(reg, dict) or reg.get('contract') != REGISTRY_CONTRACT:
        raise ChildProtocolError(f'registry contract is not {REGISTRY_CONTRACT}: {path}')
    for key in ('version', 'suites', 'children', 'changes', 'baseline'):
        if key not in reg:
            raise ChildProtocolError(f'registry lacks {key!r}')
    scopes = {f'suite:{k}': v for k, v in reg['suites'].items()}
    scopes.update({f'child:{k}': v for k, v in reg['children'].items()})
    for change in reg['changes']:
        if not isinstance(change, dict) or change.get('scope') not in scopes or \
                change.get('kind') not in ('add', 'remove', 'rename') or \
                not change.get('task') or not change.get('reason') or \
                not change.get('reviewed'):
            raise ChildProtocolError(f'malformed registry change (scope, kind, task, reason '
                                     f'and reviewed are required): {change}')
        if change['kind'] == 'rename':
            if not (isinstance(change.get('map'), list) and all(
                    isinstance(p, list) and len(p) == 2 and _str_list(p)
                    for p in change['map'])):
                raise ChildProtocolError(f'rename needs map [[old, new], …]: {change}')
        elif not _str_list(change.get('ids')):
            raise ChildProtocolError(f'{change["kind"]} needs ids: {change}')
    for scope, entry in scopes.items():
        if not isinstance(entry, dict) or not _str_list(entry.get('ids')) or \
                not isinstance(entry.get('baseline_sha256'), str):
            raise ChildProtocolError(f'registry {scope}: ids and baseline_sha256 required')
        changes = [c for c in reg['changes'] if c['scope'] == scope]
        if ids_digest(replay_baseline(entry['ids'], changes)) != entry['baseline_sha256']:
            raise ChildProtocolError(f'registry {scope}: current IDs do not replay to the '
                                     f'frozen baseline (unreviewed edit?)')
    return reg


def active_source_root(root):
    version = (Path(root) / 'VERSION').read_text(encoding='utf-8').strip()
    return f'versions/v{version}/source'


def child_spec(script, root=None, registry=None):
    """The registry's expectations for one wrapper file (repo-relative ``script``)."""
    root = Path(root or ROOT).resolve()
    reg = registry if isinstance(registry, dict) else load_registry(
        registry or root / REGISTRY_NAME)
    script = Path(script).resolve()
    try:
        rel = script.relative_to(root).as_posix()
    except ValueError:
        raise ChildProtocolError(f'{script} is outside the repository {root}') from None
    entry = reg['children'].get(rel)
    if entry is None:
        raise ChildProtocolError(f'no registry entry for {rel}: a new wrapper needs an '
                                 f'explicit, reviewed registry update')
    required = {'ids', 'baseline_sha256', 'wrapper_ids', 'source_root', 'source_policy',
                'profile', 'extra_first_party', 'cwd_artifacts', 'require_core'}
    if set(entry) != required:
        raise ChildProtocolError(f'registry child {rel}: keys must be {sorted(required)}')
    source_root = entry['source_root']
    if entry['source_policy'] == ACTIVE:
        if source_root != active_source_root(root):
            raise ChildProtocolError(f'registry child {rel}: active source root '
                                     f'{source_root} is not the VERSION root '
                                     f'{active_source_root(root)}')
    elif entry['source_policy'] == HISTORICAL:
        if source_root == active_source_root(root):
            raise ChildProtocolError(f'registry child {rel}: historical root equals active')
    else:
        raise ChildProtocolError(f'registry child {rel}: unknown source policy')
    if not (root / source_root).is_dir():
        raise ChildProtocolError(f'registry child {rel}: source root {source_root} missing')
    profile = entry['profile']
    if profile != {'policy': SANITIZED} and not (
            isinstance(profile, dict) and set(profile) == {'policy', 'value'}
            and profile['policy'] == EXPLICIT and isinstance(profile['value'], str)
            and profile['value']):
        raise ChildProtocolError(f'registry child {rel}: profile must be '
                                 f'{{"policy": "sanitized"}} or explicit with a value')
    if not (_str_list(entry['ids']) and entry['ids']):
        raise ChildProtocolError(f'registry child {rel}: empty expected ID list')
    for key in ('wrapper_ids', 'extra_first_party', 'cwd_artifacts'):
        if not isinstance(entry[key], list) or not all(isinstance(v, str) and v
                                                       for v in entry[key]):
            raise ChildProtocolError(f'registry child {rel}: {key} must be a list of strings')
    return dict(entry, script=rel, root=str(root))


# ------------------------------------------------------------------ discovery helpers
def _module_cases(namespace):
    return {name: obj for name, obj in namespace.items()
            if isinstance(obj, type) and issubclass(obj, unittest.TestCase)
            and obj.__module__ == namespace['__name__']}


def child_suite(namespace, wrapper, child_cases, loader=None):
    """The child suite; every TestCase of the module must be a child case or the wrapper."""
    loader = loader or unittest.TestLoader()
    names = list(child_cases)
    if not names or len(names) != len(set(names)) or not all(isinstance(n, str) for n in names):
        raise ChildProtocolError(f'CHILD_CASES must be unique class names: {names}')
    cases = _module_cases(namespace)
    if wrapper is None or cases.get(wrapper.__name__) is not wrapper:
        raise ChildProtocolError('the wrapper must be a TestCase of this module')
    if wrapper.__name__ in names:
        raise ChildProtocolError('the wrapper cannot be a child case (recursion)')
    missing = [n for n in names if n not in cases]
    if missing:
        raise ChildProtocolError(f'CHILD_CASES not defined as TestCases here: {missing}')
    stray = sorted(set(cases) - set(names) - {wrapper.__name__})
    if stray:
        raise ChildProtocolError(f'TestCase classes neither child cases nor the wrapper '
                                 f'(would never run): {stray}')
    return unittest.TestSuite(loader.loadTestsFromTestCase(cases[n]) for n in names)


def load_tests(namespace, loader, wrapper, child_cases):
    """Discovery sees only the wrapper; the child (``__main__``) sees the child cases."""
    suite = child_suite(namespace, wrapper, child_cases, loader)   # validates in both modes
    if namespace['__name__'] == '__main__':
        return suite
    return loader.loadTestsFromTestCase(wrapper)


# ------------------------------------------------------------------ child side
def _normal_id(test, stem):
    tid = test.id()
    return stem + tid[len('__main__'):] if tid.startswith('__main__.') else tid


class _Recorder(unittest.TextTestResult):
    def __init__(self, stream, descriptions, verbosity, *, stem):
        super().__init__(stream, descriptions, verbosity)
        self.stem, self.entries, self.diagnostics, self._open = stem, [], [], {}

    def _entry(self, test):
        entry = self._open.get(id(test))
        if entry is None:                      # e.g. setUpClass errors: never started
            entry = {'id': _normal_id(test, self.stem), 'outcomes': [], 'subtests_passed': 0,
                     'seconds': 0.0}
            self.entries.append(entry)
        return entry

    def _note(self, test, outcome, detail=None):
        self._entry(test)['outcomes'].append(outcome)
        if detail is not None:
            self.diagnostics.append({'id': _normal_id(test, self.stem), 'outcome': outcome,
                                     'detail': detail[-4000:]})

    def startTest(self, test):
        super().startTest(test)
        entry = {'id': _normal_id(test, self.stem), 'outcomes': [], 'subtests_passed': 0,
                 'seconds': 0.0, '_t0': time.monotonic()}
        self.entries.append(entry)
        self._open[id(test)] = entry

    def stopTest(self, test):
        super().stopTest(test)
        entry = self._open.pop(id(test), None)
        if entry is not None:
            entry['seconds'] = round(time.monotonic() - entry.pop('_t0'), 6)

    def addSuccess(self, test):
        super().addSuccess(test)
        self._note(test, 'success')

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._note(test, 'failure', self._exc_info_to_string(err, test))

    def addError(self, test, err):
        super().addError(test, err)
        self._note(test, 'error', self._exc_info_to_string(err, test))

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._note(test, 'skip', str(reason))

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._note(test, 'expected_failure', self._exc_info_to_string(err, test))

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._note(test, 'unexpected_success', '')

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is None:
            self._entry(test)['subtests_passed'] += 1
        else:
            kind = 'subtest_failure' if issubclass(err[0], test.failureException) \
                else 'subtest_error'
            self._note(test, kind, f'{subtest.id()}\n' + self._exc_info_to_string(err, test))


def first_party_modules(root):
    """Every loaded module whose file lies in the repository (virtualenvs excluded)."""
    real = os.path.realpath(root)
    out = {}
    for name, module in list(sys.modules.items()):
        path = getattr(module, '__file__', None)
        if not path or not os.path.isabs(path):     # e.g. PySide6's embedded shibokensupport
            continue
        p = os.path.realpath(path)
        if p.startswith(real + os.sep) and os.path.isfile(p):
            rel = p[len(real) + 1:].replace(os.sep, '/')
            if not rel.split('/', 1)[0].startswith('.venv'):
                out[name] = rel
    return dict(sorted(out.items()))


def _relative(entry, root):
    real = os.path.realpath(root)
    p = os.path.realpath(entry or '.')
    return p[len(real) + 1:] if p.startswith(real + os.sep) else ('<cwd>' if not entry else p)


def run_child(namespace, wrapper, child_cases, record_path, *, root=None):
    """Child side: run the child cases here and write the record; exit status 0/1."""
    root = Path(root or Path(namespace['__file__']).resolve().parents[1])
    started, t0 = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), time.monotonic()
    env_at_start = os.environ.get(PROFILE_ENV)
    stem = Path(namespace['__file__']).stem
    suite = child_suite(namespace, wrapper, child_cases)
    runner = unittest.TextTestRunner(stream=sys.stderr, verbosity=2,
                                     resultclass=functools.partial(_Recorder, stem=stem))
    result = runner.run(suite)
    modules = first_party_modules(root)
    profiles = sys.modules.get('core.machine.machine_profiles')
    record = {
        'contract': RECORD_CONTRACT,
        'script': Path(namespace['__file__']).resolve().relative_to(root.resolve()).as_posix(),
        'module_stem': stem,
        'child_cases': list(child_cases),
        'tests_run': result.testsRun,
        'results': result.entries,
        'diagnostics': result.diagnostics,
        'first_party_modules': modules,
        'core_file': modules.get('core'),
        'sys_path_head': [_relative(p, root) for p in sys.path[:6]],
        'profile': {'env_at_import': _PROFILE_AT_IMPORT, 'env_at_start': env_at_start,
                    'env_at_end': os.environ.get(PROFILE_ENV),
                    'default_profile': getattr(profiles, 'DEFAULT_PROFILE', None)},
        'python': {'executable': sys.executable, 'version': sys.version.split()[0],
                   'ignore_environment': sys.flags.ignore_environment,
                   'dont_write_bytecode': sys.flags.dont_write_bytecode},
        'cwd': os.getcwd(),
        'runtime': {'started_utc': started, 'seconds': round(time.monotonic() - t0, 3)},
        'was_successful': result.wasSuccessful(),
    }
    if record_path:
        tmp = Path(str(record_path) + '.partial')
        tmp.write_text(json.dumps(record, indent=1, sort_keys=True), encoding='utf-8')
        os.replace(tmp, record_path)
    return 0 if result.wasSuccessful() and result.testsRun > 0 else 1


def main(namespace, wrapper, child_cases, argv=None):
    """Script entry: ``--child-record PATH`` = protocol child; otherwise unittest.main()."""
    argv = sys.argv[1:] if argv is None else list(argv)
    if '--child-record' in argv:
        i = argv.index('--child-record')
        if i + 1 >= len(argv):
            print('--child-record needs a path', file=sys.stderr)
            sys.exit(2)
        sys.exit(run_child(namespace, wrapper, child_cases, argv[i + 1]))
    unittest.main(module=namespace['__name__'])


# ------------------------------------------------------------------ parent side
_FIELDS = {'contract': str, 'script': str, 'module_stem': str, 'child_cases': list,
           'tests_run': int, 'results': list, 'diagnostics': list,
           'first_party_modules': dict, 'core_file': (str, type(None)), 'sys_path_head': list,
           'profile': dict, 'python': dict, 'cwd': str, 'runtime': dict,
           'was_successful': bool}


def _is(value, kind):
    if kind is int:
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, kind)


def check_record(record, spec, *, exit_code=0, cwd_entries=(), timed_out=None,
                 malformed=None):
    """All reasons why ``record`` does not prove ``spec`` (empty list = proven).
    ``timed_out`` is the timeout in seconds when the child was killed, else None."""
    problems = []
    if timed_out is not None:
        problems.append(f'child timed out after {timed_out} s')
    elif exit_code != 0:
        problems.append(f'child exit code {exit_code}')
    written = sorted(set(cwd_entries) - set(spec['cwd_artifacts']))
    if written:
        problems.append(f'child wrote into its working directory: {written}')
    if malformed:
        problems.append(malformed)
        return problems
    if record is None:
        problems.append('child record missing')
        return problems
    if not isinstance(record, dict) or record.get('contract') != RECORD_CONTRACT:
        problems.append(f'unexpected child record contract '
                        f'{record.get("contract") if isinstance(record, dict) else type(record)}')
        return problems
    if set(record) != set(_FIELDS):
        problems.append(f'child record fields {sorted(set(record) ^ set(_FIELDS))} '
                        f'missing or unexpected')
        return problems
    bad = [k for k, kind in _FIELDS.items() if not _is(record[k], kind)]
    results = record['results'] if isinstance(record['results'], list) else []
    entry_ok = all(isinstance(r, dict) and set(r) == {'id', 'outcomes', 'subtests_passed',
                                                       'seconds'}
                   and isinstance(r['id'], str) and isinstance(r['outcomes'], list)
                   and all(o in OUTCOMES for o in r['outcomes'])
                   and _is(r['subtests_passed'], int)
                   and isinstance(r['seconds'], (int, float)) and not isinstance(
                       r['seconds'], bool) for r in results)
    py = record['python'] if isinstance(record['python'], dict) else {}
    prof = record['profile'] if isinstance(record['profile'], dict) else {}
    modules = record['first_party_modules'] if isinstance(record['first_party_modules'],
                                                          dict) else {}
    if not entry_ok:
        bad.append('results[]')
    if set(py) != {'executable', 'version', 'ignore_environment', 'dont_write_bytecode'} or \
            not all(_is(py.get(k), int) for k in ('ignore_environment', 'dont_write_bytecode')):
        bad.append('python')
    if set(prof) != {'env_at_import', 'env_at_start', 'env_at_end', 'default_profile'} or \
            not all(isinstance(v, (str, type(None))) for v in prof.values()):
        bad.append('profile')
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in modules.items()):
        bad.append('first_party_modules')
    if bad:
        problems.append(f'malformed child record fields: {bad}')
        return problems
    if record['script'] != spec['script']:
        problems.append(f'record is for {record["script"]}, not {spec["script"]}')
    if (py['ignore_environment'], py['dont_write_bytecode']) != (1, 1):
        problems.append('child did not run with -E -B')
    ids = [r['id'] for r in results]
    if record['tests_run'] == 0 or not ids:
        problems.append('empty child suite: no test ran')
    if record['tests_run'] != len(results):
        problems.append(f'tests_run {record["tests_run"]} != {len(results)} result entries '
                        f'(errors outside tests?)')
    actual, expected = collections.Counter(ids), collections.Counter(spec['ids'])
    if actual != expected:
        missing = sorted((expected - actual).elements())
        extra = sorted((actual - expected).elements())
        dup = sorted(i for i, n in actual.items() if n > 1)
        problems.append(f'test IDs differ from the registry: missing {missing}, unexpected '
                        f'{extra}, duplicated {dup} (ran {len(ids)}, expected '
                        f'{len(spec["ids"])})')
    not_passed = {r['id']: r['outcomes'] for r in results if r['outcomes'] != ['success']}
    if not_passed:
        problems.append(f'not passed: {not_passed}')
    if not record['was_successful']:
        problems.append('child result was not successful')
    root = spec['source_root'].rstrip('/') + '/'
    allowed = set(spec['extra_first_party']) | {spec['script'], 'tests/child_protocol.py'}
    if spec['require_core'] and record['core_file'] != root + 'core/__init__.py':
        problems.append(f'core package loaded from {record["core_file"]}, expected '
                        f'{root}core/__init__.py')
    foreign = {n: p for n, p in modules.items() if not p.startswith(root) and p not in allowed}
    if foreign:
        problems.append(f'first-party modules outside {root} and the allowlist: {foreign}')
    if modules.get('core') != record['core_file']:
        problems.append('core_file disagrees with first_party_modules')
    if spec['profile'] == {'policy': SANITIZED}:
        if prof['env_at_import'] is not None or prof['env_at_start'] is not None:
            problems.append('the ambient profile variable reached the child')
    elif prof['env_at_start'] != spec['profile']['value'] or \
            prof['env_at_import'] != spec['profile']['value']:
        problems.append(f'explicit profile {spec["profile"]["value"]!r} not in force in the '
                        f'child ({prof["env_at_import"]!r}, {prof["env_at_start"]!r})')
    return problems


def child_environment(spec, tmp):
    """Controlled child environment; returns (env, removed names, set names)."""
    env, removed = {}, []
    for key, value in os.environ.items():
        if key.startswith('PYTHON') or key in (PROFILE_ENV, RECORD_DIR_ENV, DEPTH_ENV):
            removed.append(key)
        else:
            env[key] = value
    env[DEPTH_ENV] = '1'
    env['TMPDIR'] = str(tmp)
    set_names = [DEPTH_ENV, 'TMPDIR']
    if spec['profile'] != {'policy': SANITIZED}:
        env[PROFILE_ENV] = spec['profile']['value']
        set_names.append(PROFILE_ENV)
    return env, sorted(removed), set_names


def _keep(directory, stem, verdict, record_bytes, output):
    """Copy the record, the raw child log and the verdict into ``directory``."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    n, suffix = 1, ''
    while (directory / f'{stem}{suffix}.verdict.json').exists():
        n += 1
        suffix = f'.{n}'
    names = {'record': f'{stem}{suffix}.record.json', 'log': f'{stem}{suffix}.child.log',
             'verdict': f'{stem}{suffix}.verdict.json'}
    if record_bytes is not None:
        (directory / names['record']).write_bytes(record_bytes)
    (directory / names['log']).write_text(output, encoding='utf-8')
    verdict['kept'] = {k: v for k, v in names.items() if k != 'record' or record_bytes}
    (directory / names['verdict']).write_text(json.dumps(verdict, indent=1, sort_keys=True),
                                              encoding='utf-8')


def verify_child(test, script, *, timeout, root=None, registry=None, python=None):
    """Parent side: run ``script`` as a protocol child and fail closed (see module doc).

    ``test`` is the calling wrapper TestCase (its ID must be registered) or None; ``root``,
    ``registry`` and ``python`` exist for fixtures and default to this repository."""
    if os.environ.get(DEPTH_ENV):
        raise ChildProtocolError('recursive wrapper: verify_child called inside a child')
    root = Path(root or ROOT).resolve()
    spec = child_spec(script, root, registry)
    script = Path(script).resolve()
    wrapper_id = test.id() if test is not None else None
    problems = []
    if wrapper_id is not None and wrapper_id not in spec['wrapper_ids']:
        problems.append(f'wrapper {wrapper_id} is not registered for {spec["script"]}')
    with tempfile.TemporaryDirectory(prefix='fiveaxis-child-') as base:
        cwd, out, tmp = (Path(base) / n for n in ('cwd', 'out', 'tmp'))
        for d in (cwd, out, tmp):
            d.mkdir()
        record_path = out / 'record.json'
        env, removed, set_names = child_environment(spec, tmp)
        argv = [python or sys.executable, '-E', '-B', str(script), '--child-record',
                str(record_path)]
        t0, timed_out = time.monotonic(), None
        try:
            proc = subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, text=True,
                                  timeout=timeout)
            exit_code, output = proc.returncode, proc.stdout + proc.stderr
        except subprocess.TimeoutExpired as exc:
            timed_out, exit_code = timeout, None
            output = ''.join(x.decode('utf-8', 'replace') if isinstance(x, bytes) else (x or '')
                             for x in (exc.stdout, exc.stderr))
        seconds = round(time.monotonic() - t0, 3)
        cwd_entries = sorted(os.listdir(cwd))
        record_bytes = record_path.read_bytes() if record_path.is_file() else None
    record, malformed = None, None
    if record_bytes is not None:
        try:
            record = _strict_json(record_bytes.decode('utf-8'), 'child record')
        except (ChildProtocolError, UnicodeDecodeError) as exc:
            malformed = f'child record malformed ({exc})'
    problems += check_record(record, spec, exit_code=exit_code, cwd_entries=cwd_entries,
                             timed_out=timed_out, malformed=malformed)
    verdict = {'contract': VERDICT_CONTRACT, 'wrapper_id': wrapper_id, 'script': spec['script'],
               'source_root': spec['source_root'], 'profile': spec['profile'],
               'expected_ids': len(spec['ids']), 'expected_ids_sha256': ids_digest(spec['ids']),
               'tests_run': record.get('tests_run') if isinstance(record, dict) else None,
               'argv': ['<python>' if i == 0 else a for i, a in enumerate(argv)],
               'python': argv[0], 'env_removed': removed, 'env_set': set_names,
               'timeout_s': timeout, 'exit': exit_code, 'timed_out': timed_out is not None,
               'seconds': seconds, 'cwd_entries': cwd_entries,
               'record_present': record_bytes is not None, 'ok': not problems,
               'problems': problems}
    keep = os.environ.get(RECORD_DIR_ENV)
    if keep:
        _keep(keep, script.stem, verdict, record_bytes, output)
    if problems:
        raise ChildProtocolError('; '.join(problems) + '\n--- child output (tail)\n'
                                 + output[-OUTPUT_TAIL:])
    return verdict
